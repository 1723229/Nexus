"""The end of a turn, written as one transaction: the final state, the reply, the closing event and the notice.

The caller opens the transaction and commits it, so either all of it is stored or none of it is.  A reader who finds
the turn finished also finds its reply and its closing event.  The state change comes first and is guarded by the
lease: a worker that lost its turn after a stall writes nothing at all.

Every ending leaves an assistant message, whatever the outcome: the text produced so far and, for a failure, the
reason.  The old executor wrote one only after a success, so a failed or cancelled turn lost its reply on reload.

Text and error messages arrive already masked, the way the turn recorder produces them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..common.exceptions import ResourceExistsError, ResourceNotFoundError
from ..conversation.models import Conversation, ConversationMessage
from ..notification.models import Notification
from ..schedule.health import maybe_disable_unhealthy
from ..schedule.models import ScheduleExecution
from . import turns
from .journal import NewEvent, append_in
from .models import SessionEvent, SessionTurn
from .turns import TurnStatus

MESSAGE_ATTEMPTS = 3


@dataclass(frozen=True, slots=True)
class Ended:
    message: ConversationMessage
    event: SessionEvent


async def _parent(db: AsyncSession, turn: SessionTurn) -> ConversationMessage | None:
    if turn.input_message_id is None:
        return None
    parent: ConversationMessage | None = await db.scalar(
        select(ConversationMessage).where(
            ConversationMessage.conversation_id == turn.conversation_id,
            ConversationMessage.message_id == turn.input_message_id,
        )
    )
    return parent


async def _reply_id(db: AsyncSession, parent: ConversationMessage | None) -> str:
    """The reply takes its id from the message it answers, so the streamed reply and the stored one are one node."""
    if parent is None:
        return uuid4().hex
    candidate = f"{parent.message_id}_"
    taken = await db.scalar(select(ConversationMessage.id).where(ConversationMessage.message_id == candidate))
    return uuid4().hex if taken is not None else candidate


async def _write_reply(
    db: AsyncSession,
    conversation: Conversation,
    turn: SessionTurn,
    parent: ConversationMessage | None,
    text: str,
    error: str | None,
) -> ConversationMessage:
    blocks = [{"type": "text", "text": text}] if text else []
    message_id = await _reply_id(db, parent)
    for _ in range(MESSAGE_ATTEMPTS):
        highest: int | None = await db.scalar(
            select(func.max(ConversationMessage.sequence)).where(ConversationMessage.conversation_id == conversation.id)
        )
        message = ConversationMessage(
            conversation_id=conversation.id,
            sequence=(highest or 0) + 1,
            role="assistant",
            content=text,
            created_by=conversation.created_by,
            message_id=message_id,
            parent_message_id=parent.message_id if parent else None,
            sender="assistant",
            is_created_by_user=False,
            endpoint=turn.provider,
            model=turn.model,
            artifacts_mode=parent.artifacts_mode if parent else None,
            content_json=json.dumps(blocks, ensure_ascii=False),
            attachments_json="[]",
            files_json="[]",
            error=error,
        )
        message.turn_id = turn.id
        try:
            async with db.begin_nested():
                db.add(message)
                await db.flush()
        except IntegrityError:
            # A message added meanwhile took the sequence number; a clash on the id is as unlikely as it is harmless.
            message_id = uuid4().hex
            continue
        return message
    raise ResourceExistsError("The reply could not be stored: its sequence number kept clashing")


async def end_turn(
    db: AsyncSession,
    turn: SessionTurn,
    owner: str,
    status: TurnStatus,
    *,
    text: str = "",
    error_code: str | None = None,
    error_message: str | None = None,
    stop_reason: str | None = None,
    now: datetime | None = None,
) -> Ended | None:
    """End a turn the worker still holds; None, with nothing written, when the lease is no longer the worker own."""
    moment = now or datetime.now(UTC)
    finished = await turns.finish(
        db, turn.id, owner, status, error_code=error_code, error_message=error_message, stop_reason=stop_reason, now=moment
    )
    if not finished:
        return None
    return await record_end(
        db,
        turn,
        status,
        text=text,
        error_code=error_code,
        error_message=error_message,
        stop_reason=stop_reason,
        moment=moment,
    )


async def record_end(
    db: AsyncSession,
    turn: SessionTurn,
    status: TurnStatus,
    *,
    text: str,
    error_code: str | None,
    error_message: str | None,
    stop_reason: str | None,
    moment: datetime,
) -> Ended:
    """Write what follows from a turn that has just ended: its reply, the closing event, the conversation and the notice.

    The caller has already moved the turn to its final state, in the same transaction.
    """
    conversation = await db.get(Conversation, turn.conversation_id)
    if conversation is None:
        raise ResourceNotFoundError("Conversation not found")
    parent = await _parent(db, turn)
    message = await _write_reply(db, conversation, turn, parent, text, error_message)
    payload = {
        "status": status.value,
        "error_code": error_code,
        "error_message": error_message,
        "stop_reason": stop_reason,
        "message_id": message.message_id,
        "attempt": turn.attempt,
    }
    event = await append_in(
        db,
        conversation.id,
        NewEvent(event_id=f"{turn.id}:turn_finished", event_type="turn_finished", payload=payload, turn_id=turn.id),
    )
    if status == TurnStatus.FAILED:
        conversation.last_error_code, conversation.last_error_message = error_code, error_message
    elif status == TurnStatus.SUCCEEDED:
        conversation.last_error_code = conversation.last_error_message = None
    execution: ScheduleExecution | None = await db.scalar(select(ScheduleExecution).where(ScheduleExecution.turn_id == turn.id))
    if execution is not None:
        execution.status, execution.finished_at, execution.error_message = status.value, moment, error_message
        execution.error_code = error_code
        if status == TurnStatus.FAILED:
            # A schedule that keeps failing is stopped in the transaction that records the failure, before another fire.
            await maybe_disable_unhealthy(db, execution.job_id, now=moment)
    body = f"Turn {turn.id} ended: {status.value}." + (f" {error_message}" if error_message else "")
    db.add(Notification(user_id=conversation.created_by, kind=f"turn.{status.value}", title=f"Turn {status.value}", body=body))
    return Ended(message, event)


async def reclaim_expired_turns(db: AsyncSession, *, now: datetime | None = None) -> list[Ended]:
    """Fail every turn whose lease ran out, once, and leave what a reader of each one expects to find.

    The reply is empty, since what the worker produced before it stopped is in the journal, and it says why the turn failed.
    The caller commits.
    """
    moment = now or datetime.now(UTC)
    ended: list[Ended] = []
    for turn_id, _ in await turns.reclaim_expired(db, now=moment):
        turn = await db.get(SessionTurn, turn_id, populate_existing=True)
        if turn is None:
            continue
        ended.append(
            await record_end(
                db,
                turn,
                TurnStatus.FAILED,
                text="",
                error_code=turns.LEASE_EXPIRED_CODE,
                error_message=turn.error_message,
                stop_reason=None,
                moment=moment,
            )
        )
    return ended
