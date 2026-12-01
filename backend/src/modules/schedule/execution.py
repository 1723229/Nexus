"""Turning one fire of a schedule into a conversation with its prompt and a turn that answers it.

An execution row (made by the poll, or by a manual run) is claimed by an atomic update from queued to running, so a message
delivered twice, or the poll's redelivery of one it thinks was lost, makes one conversation.  The conversation, its message
and its turn are written in one transaction and the turn is handed to whoever runs turns afterwards, the way an interactive
prompt is.  What goes wrong ends the execution as failed with a code, never as a task that raised and left it running.

This module needs no broker, so the API runs a manual fire through it directly and the worker runs the polled ones.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select, update

from ...infrastructure.acp.providers import default_registry
from ...infrastructure.config.settings import get_settings
from ..conversation.models import Conversation, ConversationMessage
from ..session import turns
from ..session.journal import SessionFactory
from ..session.models import SessionTurn
from ..session.tasks import dispatch_turn
from .models import ScheduleExecution, ScheduleJob

logger = logging.getLogger(__name__)

MANUAL_PREFIX = "manual:"

Dispatch = Callable[[int], Awaitable[None]]


def manual_tick() -> str:
    return f"{MANUAL_PREFIX}{uuid4().hex}"


async def _end(session_factory: SessionFactory, execution_id: int, status: str, code: str, message: str) -> None:
    async with session_factory() as db:
        await db.execute(
            update(ScheduleExecution)
            .where(ScheduleExecution.id == execution_id, ScheduleExecution.turn_id.is_(None))
            .values(status=status, error_code=code, error_message=message, finished_at=datetime.now(UTC))
            .execution_options(synchronize_session=False)
        )
        await db.commit()


async def execute(session_factory: SessionFactory, job_id: int, tick: str, *, dispatch: Dispatch = dispatch_turn) -> int | None:
    """Run the queued execution of (job, tick); the id of the turn it queued, or None when there is nothing to run.

    None means another worker has it, it is already over, or it ended here without a turn (the reason is on its row).
    """
    async with session_factory() as db:
        claimed = await db.scalar(
            update(ScheduleExecution)
            .where(ScheduleExecution.job_id == job_id, ScheduleExecution.tick == tick, ScheduleExecution.status == "queued")
            .values(status="running", started_at=datetime.now(UTC))
            .returning(ScheduleExecution.id)
            .execution_options(synchronize_session=False)
        )
        await db.commit()
    if claimed is None:
        return None
    execution_id: int = claimed

    try:
        async with session_factory() as db:
            job = await db.get(ScheduleJob, job_id)
            if job is None:
                await _end(session_factory, execution_id, "skipped", "job_deleted", "The schedule no longer exists")
                return None
            if not job.enabled and not tick.startswith(MANUAL_PREFIX):
                await _end(session_factory, execution_id, "skipped", "job_stopped", "The schedule was stopped")
                return None
            provider = job.provider if job.provider_explicit else get_settings().ACP_DEFAULT_PROVIDER
            try:
                default_registry().get(provider)
            except KeyError as error:
                await _end(session_factory, execution_id, "failed", "provider_unavailable", str(error))
                return None
            conversation = Conversation(
                project_id=job.project_id,
                created_by=job.created_by,
                title=f"Schedule: {job.name}",
                agent_id=job.agent_id,
                provider=provider,
            )
            db.add(conversation)
            await db.flush()
            message = ConversationMessage(
                conversation_id=conversation.id, sequence=1, role="user", content=job.prompt, created_by=job.created_by
            )
            db.add(message)
            await db.flush()
            turn, _ = await turns.create(db, conversation.id, provider, input_message_id=message.message_id)
            await db.execute(update(ScheduleExecution).where(ScheduleExecution.id == execution_id).values(turn_id=turn.id))
            await db.commit()
            turn_id = turn.id
    except Exception as error:
        logger.exception("schedule %s tick %s could not be started", job_id, tick)
        await _end(session_factory, execution_id, "failed", "start_failed", f"{type(error).__name__}: {error}")
        return None

    try:
        await dispatch(turn_id)
    except Exception as error:
        # The turn stays queued, and the poll does not know it: say so on the execution rather than leave it waiting.
        logger.exception("the turn %s of schedule %s was not handed over", turn_id, job_id)
        async with session_factory() as db:
            await db.execute(
                update(ScheduleExecution)
                .where(ScheduleExecution.id == execution_id)
                .values(status="failed", error_code="dispatch_failed", error_message=str(error), finished_at=datetime.now(UTC))
                .execution_options(synchronize_session=False)
            )
            await turns.request_cancel(db, turn_id)
            await db.commit()
        return None
    return turn_id


async def conversation_of(session_factory: SessionFactory, turn_id: int) -> int | None:
    async with session_factory() as db:
        found = await db.scalar(select(SessionTurn.conversation_id).where(SessionTurn.id == turn_id))
    return int(found) if found is not None else None
