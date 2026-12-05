"""Model domain: the endpoints and keys an administrator makes the default for each agent kind.

A personal key lives in the account's own files, not here. The key stored on a row is
encrypted, and an API response only ever shows it masked.
"""

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base


class ModelEndpoint(Base, TimestampMixin):
    """One endpoint and key an agent kind can run on."""

    __tablename__ = "model_endpoint"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    agent_kind: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(100), unique=True)
    base_url: Mapped[str] = mapped_column(String(300))
    api_key_ciphertext: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_account.id"), index=True)

    default_model: Mapped[str | None] = mapped_column(String(200), default=None)
    models: Mapped[list] = mapped_column(JSONB, default_factory=list)
    enabled: Mapped[bool] = mapped_column(default=True)
    is_default: Mapped[bool] = mapped_column(default=False)

    __table_args__ = (
        Index("uq_model_endpoint_default", "agent_kind", unique=True, postgresql_where=text("is_default")),
        CheckConstraint("agent_kind IN ('claude-code', 'codex')", name="agent_kind"),
    )

    def __repr__(self) -> str:
        return f"{self.name} ({self.agent_kind})"
