"""Model providers, verified routes and the effective execution policy."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base


class ModelProvider(Base, TimestampMixin):
    __tablename__ = "model_provider"

    id: Mapped[int] = mapped_column(primary_key=True, init=False)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("user_account.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    protocol: Mapped[str] = mapped_column(String(40))
    base_url: Mapped[str] = mapped_column(String(300))
    api_key_ciphertext: Mapped[str] = mapped_column(Text, repr=False)
    credential_revision: Mapped[int] = mapped_column(default=1)
    revision: Mapped[int] = mapped_column(default=1)
    revoked: Mapped[bool] = mapped_column(default=False)


class ModelRoute(Base, TimestampMixin):
    __tablename__ = "model_route"

    id: Mapped[int] = mapped_column(primary_key=True, init=False)
    provider_id: Mapped[int] = mapped_column(ForeignKey("model_provider.id"), index=True)
    model: Mapped[str] = mapped_column(String(200))
    revision: Mapped[int] = mapped_column(default=1)
    revoked: Mapped[bool] = mapped_column(default=False)
    tested_executor: Mapped[str | None] = mapped_column(String(64), default=None)
    tested_provider_revision: Mapped[int | None] = mapped_column(default=None)
    tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    tested_effort: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), default=None)


class ExecutionPolicy(Base):
    __tablename__ = "execution_policy"

    scope_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    executor_id: Mapped[str | None] = mapped_column(String(64), default=None)
    active_route_id: Mapped[int | None] = mapped_column(ForeignKey("model_route.id"), default=None)
    revision: Mapped[int] = mapped_column(default=1)
