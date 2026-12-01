from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base


class AgentDefinition(Base, TimestampMixin):
    __tablename__ = "agent_definitions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, default=None)


class AgentVersion(Base, TimestampMixin):
    __tablename__ = "agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agent_versions_agent_version"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    agent_id: Mapped[int] = mapped_column(ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    published: Mapped[bool] = mapped_column(default=False)


class ProviderCredential(Base, TimestampMixin):
    __tablename__ = "agent_provider_credentials"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", "label", name="uq_agent_provider_credentials_user_provider_label"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    secret_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    env_var: Mapped[str] = mapped_column(String(120), nullable=False, default="")
