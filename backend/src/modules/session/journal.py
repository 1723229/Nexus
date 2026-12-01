"""Durable, per-conversation event journal.

``JournalWriter.append`` allocates ``seq`` with an atomic ``UPDATE ... RETURNING`` on the conversation's
cursor row, inside the transaction that inserts the event.  The row lock is held until commit, so ``seq``
order is commit order and a rolled-back write leaves no gap.  ``event_id`` is looked up first, so a retried
write returns the stored event instead of spending a sequence number; a concurrent duplicate is stopped by
the unique constraint, which rolls back the whole transaction, sequence number included.

The journal targets PostgreSQL.  Sessions come from the application's factory, which does not expire
attributes on commit.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ConversationEventCursor, SessionEvent

SessionFactory = Callable[[], AsyncSession]

_ENSURE_CURSOR = text(
    "INSERT INTO conversation_event_cursors (conversation_id, last_seq, created_at) "
    "VALUES (:conversation_id, 0, now()) ON CONFLICT (conversation_id) DO NOTHING"
)
_NEXT_SEQ = text(
    "UPDATE conversation_event_cursors SET last_seq = last_seq + 1, updated_at = now() "
    "WHERE conversation_id = :conversation_id RETURNING last_seq"
)


@dataclass(frozen=True, slots=True)
class NewEvent:
    """What a producer knows about an event; the journal adds ``seq``."""

    event_id: str
    event_type: str
    payload: Mapping[str, Any]
    turn_id: int | None = None
    attempt_number: int | None = None
    item_id: str | None = None
    item_kind: str | None = None


class JournalWriter:
    """Appends durable events, one short transaction per event."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def append(self, conversation_id: int, event: NewEvent) -> SessionEvent:
        """Store ``event`` and return it; an ``event_id`` already stored returns the stored row."""
        async with self._session_factory() as db:
            stored = await _find(db, conversation_id, event.event_id)
            if stored is not None:
                return stored
            try:
                row = await _insert(db, conversation_id, event)
                await db.commit()
            except IntegrityError:
                await db.rollback()
                stored = await _find(db, conversation_id, event.event_id)
                if stored is None:
                    raise
                return stored
            return row


async def read_events(
    db: AsyncSession,
    conversation_id: int,
    *,
    after_seq: int | None = None,
    before_seq: int | None = None,
    limit: int = 100,
    turn_id: int | None = None,
) -> list[SessionEvent]:
    """Durable events ordered by ``seq``.

    With ``after_seq`` the page starts right after it and runs forward.  Without it the page is the newest
    ``limit`` events below ``before_seq`` (or the newest overall), returned oldest first.
    """
    statement = select(SessionEvent).where(SessionEvent.conversation_id == conversation_id)
    if after_seq is not None:
        statement = statement.where(SessionEvent.seq > after_seq)
    if before_seq is not None:
        statement = statement.where(SessionEvent.seq < before_seq)
    if turn_id is not None:
        statement = statement.where(SessionEvent.turn_id == turn_id)
    newest_first = after_seq is None
    ordering = SessionEvent.seq.desc() if newest_first else SessionEvent.seq
    rows = list((await db.scalars(statement.order_by(ordering).limit(limit))).all())
    return rows[::-1] if newest_first else rows


async def last_seq(db: AsyncSession, conversation_id: int) -> int:
    """The highest committed ``seq`` of the conversation, or 0 when it has no events."""
    value = await db.scalar(
        select(ConversationEventCursor.last_seq).where(ConversationEventCursor.conversation_id == conversation_id)
    )
    return value or 0


async def append_in(db: AsyncSession, conversation_id: int, event: NewEvent) -> SessionEvent:
    """Store ``event`` in the caller's transaction, which the caller commits.

    An ``event_id`` that is already stored returns the stored row.

    The insert runs in a savepoint, so losing a race to the same ``event_id`` undoes only the insert and the sequence
    number it spent, never the caller's other writes.  The conversation's cursor row stays locked until the caller
    commits, so the transaction should be short.
    """
    stored = await _find(db, conversation_id, event.event_id)
    if stored is not None:
        return stored
    try:
        async with db.begin_nested():
            return await _insert(db, conversation_id, event)
    except IntegrityError:
        stored = await _find(db, conversation_id, event.event_id)
        if stored is None:
            raise
        return stored


async def _find(db: AsyncSession, conversation_id: int, event_id: str) -> SessionEvent | None:
    stored: SessionEvent | None = await db.scalar(
        select(SessionEvent).where(
            SessionEvent.conversation_id == conversation_id,
            SessionEvent.event_id == event_id,
        )
    )
    return stored


async def _insert(db: AsyncSession, conversation_id: int, event: NewEvent) -> SessionEvent:
    await db.execute(_ENSURE_CURSOR, {"conversation_id": conversation_id})
    seq = (await db.execute(_NEXT_SEQ, {"conversation_id": conversation_id})).scalar_one()
    row = SessionEvent(
        conversation_id=conversation_id,
        seq=seq,
        event_id=event.event_id,
        event_type=event.event_type,
        payload_json=json.dumps(dict(event.payload), ensure_ascii=False, default=str),
        turn_id=event.turn_id,
        attempt_number=event.attempt_number,
        item_id=event.item_id,
        item_kind=event.item_kind,
    )
    db.add(row)
    await db.flush()
    return row
