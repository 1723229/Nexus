"""Turns: one user prompt and its execution, from creation to a final state.

A turn is created queued, claimed by the one worker that runs it, kept alive by a lease while it runs, and ends succeeded,
failed or cancelled.  Every change of state is one compare-and-swap UPDATE ... WHERE on the state it expects, so of two
workers claiming a turn only one wins, a turn that ended cannot end again, and a worker whose lease was taken away finds out
at its next heartbeat or finish.

A partial unique index allows one unfinished turn per conversation, so a prompt that arrives while another turn is queued
or running is rejected by the database.  Nothing here commits: the caller owns the transaction, so that the end of a turn
can be written together with the messages and events that belong to it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..common.exceptions import ResourceExistsError, ResourceNotFoundError, ValidationError
from .models import SessionTurn

LEASE_SECONDS = 60.0
CANCELLED_CODE = "cancelled"
LEASE_EXPIRED_CODE = "lease_expired"


class TurnStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


UNFINISHED = (TurnStatus.QUEUED.value, TurnStatus.RUNNING.value, TurnStatus.WAITING_USER.value)
LEASED = (TurnStatus.RUNNING.value, TurnStatus.WAITING_USER.value)
FINAL = frozenset({TurnStatus.SUCCEEDED, TurnStatus.FAILED, TurnStatus.CANCELLED})


class TurnBusyError(ResourceExistsError):
    """The conversation already has a turn that has not finished."""


def _instant(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


def _lease_end(moment: datetime, lease_seconds: float) -> datetime:
    return moment + timedelta(seconds=lease_seconds)


async def _by_key(db: AsyncSession, conversation_id: int, key: str) -> SessionTurn | None:
    found: SessionTurn | None = await db.scalar(
        select(SessionTurn).where(SessionTurn.conversation_id == conversation_id, SessionTurn.idempotency_key == key)
    )
    return found


async def create(
    db: AsyncSession,
    conversation_id: int,
    provider: str,
    *,
    input_message_id: str | None = None,
    model: str | None = None,
    reasoning_effort: str | None = None,
    idempotency_key: str | None = None,
    attempt: int = 1,
) -> tuple[SessionTurn, bool]:
    """A new queued turn and True; with an idempotency key already used in this conversation, that turn and False.

    TurnBusyError when the conversation has an unfinished turn.  The insert runs in a savepoint, so the caller can still
    roll back what it wrote beside it (the user message) and the session stays usable after a refusal.
    """
    if idempotency_key is not None:
        existing = await _by_key(db, conversation_id, idempotency_key)
        if existing is not None:
            return existing, False
    turn = SessionTurn(
        conversation_id=conversation_id,
        provider=provider,
        input_message_id=input_message_id,
        model=model,
        reasoning_effort=reasoning_effort,
        idempotency_key=idempotency_key,
        attempt=attempt,
    )
    try:
        async with db.begin_nested():
            db.add(turn)
            await db.flush()
    except IntegrityError as error:
        if idempotency_key is not None:
            existing = await _by_key(db, conversation_id, idempotency_key)
            if existing is not None:
                return existing, False  # a concurrent request with the same key won
        busy = await db.scalar(
            select(SessionTurn.id).where(SessionTurn.conversation_id == conversation_id, SessionTurn.status.in_(UNFINISHED))
        )
        if busy is not None:
            raise TurnBusyError("This conversation already has a turn in progress") from error
        raise
    return turn, True


async def claim(
    db: AsyncSession, turn_id: int, owner: str, *, lease_seconds: float = LEASE_SECONDS, now: datetime | None = None
) -> SessionTurn | None:
    """Take a queued turn for ``owner``; None when another worker already has it or it was cancelled."""
    moment = _instant(now)
    claimed = await db.scalar(
        update(SessionTurn)
        .where(SessionTurn.id == turn_id, SessionTurn.status == TurnStatus.QUEUED.value)
        .values(
            status=TurnStatus.RUNNING.value,
            lease_owner=owner,
            lease_expires_at=_lease_end(moment, lease_seconds),
            started_at=moment,
        )
        .returning(SessionTurn.id)
        .execution_options(synchronize_session=False)
    )
    if claimed is None:
        return None
    return await db.get(SessionTurn, turn_id, populate_existing=True)


async def heartbeat(
    db: AsyncSession, turn_id: int, owner: str, *, lease_seconds: float = LEASE_SECONDS, now: datetime | None = None
) -> bool:
    """Extend the lease.  False means ``owner`` no longer holds it, and the worker has to stop."""
    moment = _instant(now)
    extended = await db.scalar(
        update(SessionTurn)
        .where(SessionTurn.id == turn_id, SessionTurn.lease_owner == owner, SessionTurn.status.in_(LEASED))
        .values(lease_expires_at=_lease_end(moment, lease_seconds))
        .returning(SessionTurn.id)
        .execution_options(synchronize_session=False)
    )
    return extended is not None


async def set_waiting(db: AsyncSession, turn_id: int, owner: str, waiting: bool) -> bool:
    """Move a running turn to waiting_user (or back); False when it was not in the state that move needs."""
    source, target = (TurnStatus.RUNNING, TurnStatus.WAITING_USER) if waiting else (TurnStatus.WAITING_USER, TurnStatus.RUNNING)
    moved = await db.scalar(
        update(SessionTurn)
        .where(SessionTurn.id == turn_id, SessionTurn.lease_owner == owner, SessionTurn.status == source.value)
        .values(status=target.value)
        .returning(SessionTurn.id)
        .execution_options(synchronize_session=False)
    )
    return moved is not None


async def finish(
    db: AsyncSession,
    turn_id: int,
    owner: str,
    status: TurnStatus,
    *,
    error_code: str | None = None,
    error_message: str | None = None,
    stop_reason: str | None = None,
    now: datetime | None = None,
) -> bool:
    """End a turn the worker still holds.  False when it does not: the lease was reclaimed or the turn already ended."""
    if status not in FINAL:
        raise ValueError(f"{status} is not a final state")
    ended = await db.scalar(
        update(SessionTurn)
        .where(SessionTurn.id == turn_id, SessionTurn.lease_owner == owner, SessionTurn.status.in_(LEASED))
        .values(
            status=status.value,
            error_code=error_code,
            error_message=error_message,
            stop_reason=stop_reason,
            finished_at=_instant(now),
            lease_owner=None,
            lease_expires_at=None,
        )
        .returning(SessionTurn.id)
        .execution_options(synchronize_session=False)
    )
    return ended is not None


async def request_cancel(db: AsyncSession, turn_id: int, *, now: datetime | None = None) -> TurnStatus:
    """Cancel a queued turn at once, or flag a running one for its worker to stop; an ended turn is left alone.

    Returns the state the turn is in afterwards.
    """
    cancelled = await db.scalar(
        update(SessionTurn)
        .where(SessionTurn.id == turn_id, SessionTurn.status == TurnStatus.QUEUED.value)
        .values(
            status=TurnStatus.CANCELLED.value,
            cancel_requested=True,
            error_code=CANCELLED_CODE,
            finished_at=_instant(now),
        )
        .returning(SessionTurn.id)
        .execution_options(synchronize_session=False)
    )
    if cancelled is not None:
        return TurnStatus.CANCELLED
    await db.execute(
        update(SessionTurn)
        .where(SessionTurn.id == turn_id, SessionTurn.status.in_(LEASED))
        .values(cancel_requested=True)
        .execution_options(synchronize_session=False)
    )
    current = await db.scalar(select(SessionTurn.status).where(SessionTurn.id == turn_id))
    if current is None:
        raise ResourceNotFoundError("Turn not found")
    return TurnStatus(current)


async def reclaim_expired(db: AsyncSession, *, now: datetime | None = None) -> list[tuple[int, int]]:
    """Fail every turn whose lease ran out, once; the turn and conversation ids, so the caller can record why."""
    moment = _instant(now)
    rows = await db.execute(
        update(SessionTurn)
        .where(SessionTurn.status.in_(LEASED), SessionTurn.lease_expires_at < moment)
        .values(
            status=TurnStatus.FAILED.value,
            error_code=LEASE_EXPIRED_CODE,
            error_message="The worker running this turn stopped responding",
            finished_at=moment,
            lease_owner=None,
            lease_expires_at=None,
        )
        .returning(SessionTurn.id, SessionTurn.conversation_id)
        .execution_options(synchronize_session=False)
    )
    return [(row.id, row.conversation_id) for row in rows]


async def retry(db: AsyncSession, turn_id: int, *, idempotency_key: str | None = None) -> tuple[SessionTurn, bool]:
    """A new queued turn for the same input, one attempt later, from a failed or cancelled one."""
    previous = await db.get(SessionTurn, turn_id)
    if previous is None:
        raise ResourceNotFoundError("Turn not found")
    if previous.status not in (TurnStatus.FAILED.value, TurnStatus.CANCELLED.value):
        raise ValidationError("Only a failed or cancelled turn can be retried")
    return await create(
        db,
        previous.conversation_id,
        previous.provider,
        input_message_id=previous.input_message_id,
        model=previous.model,
        reasoning_effort=previous.reasoning_effort,
        idempotency_key=idempotency_key,
        attempt=previous.attempt + 1,
    )
