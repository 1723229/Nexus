"""MCP domain: servers an agent can call, and where each one applies.

A server's connection settings are in config, with no secret values; the values of its env
and headers are kept encrypted in secrets_ciphertext. A binding puts the server in force for
everybody or one account, the same way a skill binding does.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import SoftDeleteMixin, TimestampMixin
from ...infrastructure.database.session import Base


class McpTransport(StrEnum):
    """How the agent reaches the server."""

    STDIO = "stdio"
    HTTP = "http"
    SSE = "sse"


class McpServer(Base, TimestampMixin, SoftDeleteMixin):
    """One MCP server definition."""

    __tablename__ = "mcp_server"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    name: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[int] = mapped_column(ForeignKey("user_account.id"), index=True)
    transport: Mapped[str] = mapped_column(String(20))

    version_id: Mapped[int | None] = mapped_column(default=None)
    description: Mapped[str | None] = mapped_column(Text, default=None)
    config: Mapped[dict] = mapped_column(JSONB, default_factory=dict)
    secrets_ciphertext: Mapped[str | None] = mapped_column(Text, default=None)

    __table_args__ = (CheckConstraint("transport IN ('stdio', 'http', 'sse')", name="transport"),)

    def __repr__(self) -> str:
        return f"{self.name} ({self.transport})"


class McpVersion(Base, TimestampMixin):
    """Immutable config and credential envelope selected by its version ID."""

    __tablename__ = "mcp_version"
    id: Mapped[int] = mapped_column(primary_key=True, init=False)
    server_id: Mapped[int] = mapped_column(ForeignKey("mcp_server.id", ondelete="CASCADE"), index=True)
    version: Mapped[int]
    transport: Mapped[str] = mapped_column(String(20))
    config: Mapped[dict] = mapped_column(JSONB)
    secrets_ciphertext: Mapped[str | None] = mapped_column(Text, repr=False)
    __table_args__ = (UniqueConstraint("server_id", "version"),)


class McpAuthorization(Base, TimestampMixin):
    """Account-owned credentials for precisely one server config version."""

    __tablename__ = "mcp_authorization"
    id: Mapped[int] = mapped_column(primary_key=True, init=False)
    version_id: Mapped[int] = mapped_column(ForeignKey("mcp_version.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="disconnected")
    grant_revision: Mapped[int] = mapped_column(default=0)
    discovery: Mapped[dict | None] = mapped_column(JSONB, default=None)
    active: Mapped[str | None] = mapped_column(Text, default=None, repr=False)
    staged: Mapped[str | None] = mapped_column(Text, default=None, repr=False)
    state_digest: Mapped[str | None] = mapped_column(String(64), default=None, repr=False)
    verifier: Mapped[str | None] = mapped_column(Text, default=None, repr=False)
    pending_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    __table_args__ = (UniqueConstraint("version_id", "user_id"),)


class McpBinding(Base, TimestampMixin):
    """Activates or masks a server globally or for one account."""

    __tablename__ = "mcp_binding"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    mcp_server_id: Mapped[int] = mapped_column(ForeignKey("mcp_server.id", ondelete="CASCADE"), index=True)
    scope: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(100))

    user_id: Mapped[int | None] = mapped_column(ForeignKey("user_account.id", ondelete="CASCADE"), default=None, index=True)
    enabled: Mapped[bool] = mapped_column(default=True)

    __table_args__ = (
        CheckConstraint("scope IN ('global', 'user')", name="scope"),
        CheckConstraint(
            "(scope = 'global' AND user_id IS NULL) OR (scope = 'user' AND user_id IS NOT NULL)",
            name="scope_owner",
        ),
        Index("uq_mcp_binding_global", "name", unique=True, postgresql_where=text("scope = 'global'")),
        Index("uq_mcp_binding_user", "user_id", "name", unique=True, postgresql_where=text("scope = 'user'")),
    )

    def __repr__(self) -> str:
        return f"{self.scope}:{self.name}"
