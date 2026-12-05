"""MCP domain: servers an agent can call, and where each one applies.

A server's connection settings are in config, with no secret values; the values of its env
and headers are kept encrypted in secrets_ciphertext. A binding puts the server in force for
everybody, one account or one project, the same way a skill binding does.
"""

from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, text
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

    description: Mapped[str | None] = mapped_column(Text, default=None)
    config: Mapped[dict] = mapped_column(JSONB, default_factory=dict)
    secrets_ciphertext: Mapped[str | None] = mapped_column(Text, default=None)

    __table_args__ = (CheckConstraint("transport IN ('stdio', 'http', 'sse')", name="transport"),)

    def __repr__(self) -> str:
        return f"{self.name} ({self.transport})"


class McpBinding(Base, TimestampMixin):
    """Puts a server in force for everybody, one account or one project; the name is the server's, copied."""

    __tablename__ = "mcp_binding"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    mcp_server_id: Mapped[int] = mapped_column(ForeignKey("mcp_server.id", ondelete="CASCADE"), index=True)
    scope: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(100))

    user_id: Mapped[int | None] = mapped_column(ForeignKey("user_account.id", ondelete="CASCADE"), default=None, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), default=None, index=True)
    enabled: Mapped[bool] = mapped_column(default=True)

    __table_args__ = (
        CheckConstraint("scope IN ('global', 'user', 'project')", name="scope"),
        CheckConstraint(
            "(scope = 'global' AND user_id IS NULL AND project_id IS NULL)"
            " OR (scope = 'user' AND user_id IS NOT NULL AND project_id IS NULL)"
            " OR (scope = 'project' AND project_id IS NOT NULL AND user_id IS NULL)",
            name="scope_owner",
        ),
        Index("uq_mcp_binding_global", "name", unique=True, postgresql_where=text("scope = 'global'")),
        Index("uq_mcp_binding_user", "user_id", "name", unique=True, postgresql_where=text("scope = 'user'")),
        Index("uq_mcp_binding_project", "project_id", "name", unique=True, postgresql_where=text("scope = 'project'")),
    )

    def __repr__(self) -> str:
        return f"{self.scope}:{self.name}"
