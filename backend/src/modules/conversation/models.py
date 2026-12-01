from uuid import uuid4

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.config.settings import get_settings
from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base
from ..session import models as session_models  # noqa: F401 - registers session_turns, the target of turn_id


class Conversation(Base, TimestampMixin):
    __tablename__ = "conversation_sessions"
    __table_args__ = (Index("ix_conversations_project_id", "project_id"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    project_id: Mapped[int] = mapped_column(ForeignKey("project_definitions.id", ondelete="CASCADE"), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agent_definitions.id", ondelete="SET NULL"), default=None)
    provider: Mapped[str] = mapped_column(
        String(80), nullable=False, default_factory=lambda: get_settings().ACP_DEFAULT_PROVIDER
    )
    provider_session_id: Mapped[str | None] = mapped_column(String(255), default=None)
    session_cwd: Mapped[str | None] = mapped_column(String(500), default=None)
    session_status: Mapped[str] = mapped_column(String(30), nullable=False, default="idle")
    provider_capabilities_json: Mapped[str | None] = mapped_column(Text, default=None)
    selected_model: Mapped[str | None] = mapped_column(String(160), default=None)
    selected_reasoning_effort: Mapped[str | None] = mapped_column(String(40), default=None)
    injected_fingerprint: Mapped[str | None] = mapped_column(String(64), default=None)
    suffix_installed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_error_code: Mapped[str | None] = mapped_column(String(100), default=None)
    last_error_message: Mapped[str | None] = mapped_column(Text, default=None)


class ConversationMessage(Base, TimestampMixin):
    __tablename__ = "conversation_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence", name="uq_conversation_messages_sequence"),
        UniqueConstraint("conversation_id", "idempotency_key", name="uq_conversation_messages_idempotency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversation_sessions.id", ondelete="CASCADE"), nullable=False)
    turn_id: Mapped[int | None] = mapped_column(
        ForeignKey("session_turns.id", ondelete="SET NULL"), default=None, index=True, init=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), default=None)
    # LibreChat-compatible message identity and tree metadata.  ``id`` remains
    # the internal relational key so existing callers and foreign keys continue
    # to work while clients can use a stable string message id.
    message_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, default_factory=lambda: uuid4().hex)
    parent_message_id: Mapped[str | None] = mapped_column(String(64), default=None, index=True)
    sender: Mapped[str] = mapped_column(String(80), nullable=False, default="user")
    is_created_by_user: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    endpoint: Mapped[str | None] = mapped_column(String(120), default=None)
    model: Mapped[str | None] = mapped_column(String(160), default=None)
    content_json: Mapped[str | None] = mapped_column(Text, default=None)
    reasoning_override_json: Mapped[str | None] = mapped_column(Text, default=None)
    artifacts_mode: Mapped[str | None] = mapped_column(String(32), default=None)
    attachments_json: Mapped[str | None] = mapped_column(Text, default=None)
    files_json: Mapped[str | None] = mapped_column(Text, default=None)
    feedback_json: Mapped[str | None] = mapped_column(Text, default=None)
    is_final: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error: Mapped[str | None] = mapped_column(Text, default=None)
