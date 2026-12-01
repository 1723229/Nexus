"""Tables behind the conversation-level session event journal and its turns.

``SessionEvent.seq`` is monotonic per conversation and is the only ordering the
client may rely on.  It is handed out by an atomic ``UPDATE ... RETURNING`` on the
conversation's ``ConversationEventCursor`` row, inside the transaction that inserts
the event, never by ``max(seq) + 1``: concurrent writers cannot collide and a failed
write leaves no gap.  ``event_id`` makes a retried write idempotent.  Only durable
events are stored; streaming deltas never are.

``SessionTurn`` is one user prompt and its execution.  It carries its own lease, so no
separate attempt or lease table exists, and a partial unique index allows one
unfinished turn per conversation.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base

_UNFINISHED = "status IN ('queued', 'running', 'waiting_user')"
_LEASED = "status IN ('running', 'waiting_user')"


class SessionTurn(Base, TimestampMixin):
    """One user prompt and its execution, with the lease that guards the worker running it."""

    __tablename__ = "session_turns"
    __table_args__ = (
        UniqueConstraint("conversation_id", "idempotency_key", name="uq_session_turns_idempotency"),
        Index("uq_session_turns_unfinished", "conversation_id", unique=True, postgresql_where=text(_UNFINISHED)),
        Index("ix_session_turns_lease", "lease_expires_at", postgresql_where=text(_LEASED)),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversation_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    input_message_id: Mapped[str | None] = mapped_column(String(64), default=None, index=True)
    model: Mapped[str | None] = mapped_column(String(160), default=None)
    reasoning_effort: Mapped[str | None] = mapped_column(String(40), default=None)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="queued")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), default=None)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    lease_owner: Mapped[str | None] = mapped_column(String(120), default=None)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    error_code: Mapped[str | None] = mapped_column(String(100), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    stop_reason: Mapped[str | None] = mapped_column(String(40), default=None)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class ConversationEventCursor(Base, TimestampMixin):
    """One row per conversation holding the last sequence number handed out."""

    __tablename__ = "conversation_event_cursors"

    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversation_sessions.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class SessionEvent(Base, TimestampMixin):
    """One durable entry in a conversation's ordered event journal."""

    __tablename__ = "session_events"
    __table_args__ = (
        UniqueConstraint("conversation_id", "seq", name="uq_session_events_seq"),
        UniqueConstraint("conversation_id", "event_id", name="uq_session_events_event_id"),
        CheckConstraint("seq >= 1", name="seq_positive"),
        Index("ix_session_events_turn_id", "conversation_id", "turn_id"),
        Index("ix_session_events_item_id", "conversation_id", "item_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversation_sessions.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_id: Mapped[str] = mapped_column(String(96), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    turn_id: Mapped[int | None] = mapped_column(ForeignKey("session_turns.id", ondelete="SET NULL"), default=None)
    attempt_number: Mapped[int | None] = mapped_column(Integer, default=None)
    item_id: Mapped[str | None] = mapped_column(String(96), default=None)
    item_kind: Mapped[str | None] = mapped_column(String(32), default=None)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
