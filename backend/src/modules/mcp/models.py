from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base


class MCPServer(Base, TimestampMixin):
    __tablename__ = "mcp_servers"
    __table_args__ = (UniqueConstraint("created_by", "name", name="uq_mcp_servers_owner_name"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    transport: Mapped[str] = mapped_column(String(30), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(500), nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    runtime_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    secrets_ciphertext: Mapped[str] = mapped_column(Text, nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(default=True)


class MCPBinding(Base, TimestampMixin):
    __tablename__ = "mcp_bindings"
    __table_args__ = (
        UniqueConstraint("project_id", "server_id", name="uq_mcp_bindings_project_server"),
        UniqueConstraint("project_id", "server_name", name="uq_mcp_bindings_project_name"),
    )

    project_id: Mapped[int] = mapped_column(ForeignKey("project_definitions.id", ondelete="CASCADE"), primary_key=True)
    server_id: Mapped[int] = mapped_column(ForeignKey("mcp_servers.id", ondelete="CASCADE"), primary_key=True)
    server_name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
