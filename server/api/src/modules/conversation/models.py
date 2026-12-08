"""Conversations: the index of what runs in a sandbox.

The id is the engine's conversation id, so a row and the directory holding that
conversation's events name the same thing. The events themselves stay in that directory:
this table carries what the sidebar, the project page and the gateways read, not the
transcript.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import SoftDeleteMixin, TimestampMixin
from ...infrastructure.database.session import Base


class AgentKind(StrEnum):
    """The ACP adapter a conversation runs."""

    CLAUDE_CODE = "claude-code"
    CODEX = "codex"


class ExecutionStatus(StrEnum):
    """What the conversation is doing, as the engine last reported it."""

    IDLE = "idle"
    RUNNING = "running"
    WAITING_FOR_CONFIRMATION = "waiting_for_confirmation"
    PAUSED = "paused"
    FINISHED = "finished"
    ERROR = "error"
    STUCK = "stuck"


class Conversation(Base, TimestampMixin, SoftDeleteMixin):
    """One conversation, identified by the engine's own id."""

    __tablename__ = "conversation"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("user_account.id"), index=True)

    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="RESTRICT"), default=None, index=True)
    sandbox_profile_id: Mapped[int | None] = mapped_column(ForeignKey("sandbox_profile.id"), default=None, index=True)

    title: Mapped[str | None] = mapped_column(String(200), default=None)
    fallback_title: Mapped[str | None] = mapped_column(String(200), default=None)
    tags: Mapped[dict] = mapped_column(JSONB, default_factory=dict)
    agent_kind: Mapped[str] = mapped_column(String(64), default=AgentKind.CLAUDE_CODE.value)
    model: Mapped[str | None] = mapped_column(String(200), default=None)
    execution_status: Mapped[str] = mapped_column(String(30), default=ExecutionStatus.IDLE.value)

    execution_snapshot: Mapped[dict] = mapped_column(JSONB, default_factory=dict)
    metrics: Mapped[dict] = mapped_column(JSONB, default_factory=dict)
    injected: Mapped[dict] = mapped_column(JSONB, default_factory=dict)

    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("user_account.id"), default=None)
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    __table_args__ = (
        Index("ix_conversation_owner_updated", "owner_id", text("updated_at DESC")),
        Index("ix_conversation_project_updated", "project_id", text("updated_at DESC")),
        CheckConstraint(
            "execution_status IN ('idle', 'running', 'waiting_for_confirmation', 'paused', 'finished', 'error', 'stuck')",
            name="execution_status",
        ),
    )

    def __repr__(self) -> str:
        return f"{self.id} ({self.agent_kind}, {self.execution_status})"
