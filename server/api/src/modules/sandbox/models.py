"""Sandbox profiles and the instances they run as.

A profile is what an administrator builds: a Dockerfile, the resources a conversation
gets, and the image that came out of it. An instance is one running container: which
conversation it serves, which profile it came from, and the generations that decide
whether it may still be used or stopped.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base


class BuildStatus(StrEnum):
    """Where a profile's image stands."""

    NONE = "none"
    BUILDING = "building"
    READY = "ready"
    FAILED = "failed"


class InstanceState(StrEnum):
    """Where a container stands."""

    CREATING = "creating"
    RUNNING = "running"
    STOPPING = "stopping"
    REMOVED = "removed"
    FAILED = "failed"


ACTIVE_STATES = (InstanceState.CREATING.value, InstanceState.RUNNING.value, InstanceState.STOPPING.value)
"""The states a conversation holds at most one instance in."""


class SandboxProfile(Base, TimestampMixin):
    """An image every conversation started from it shares."""

    __tablename__ = "sandbox_profile"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    name: Mapped[str] = mapped_column(String(100), unique=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_account.id"), index=True)

    description: Mapped[str | None] = mapped_column(Text, default=None)
    dockerfile: Mapped[str] = mapped_column(Text, default="")
    build_files: Mapped[dict] = mapped_column(JSONB, default_factory=dict)
    environment: Mapped[dict] = mapped_column(JSONB, default_factory=dict)

    cpu_millicores: Mapped[int] = mapped_column(default=1500)
    memory_mib: Mapped[int] = mapped_column(default=2048)
    pids_limit: Mapped[int] = mapped_column(default=512)

    image_tag: Mapped[str | None] = mapped_column(String(200), default=None)
    image_digest: Mapped[str | None] = mapped_column(String(200), default=None)
    build_status: Mapped[str] = mapped_column(String(20), default=BuildStatus.NONE.value)
    probed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    build_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    build_log: Mapped[str | None] = mapped_column(Text, default=None)

    is_default: Mapped[bool] = mapped_column(default=False)

    __table_args__ = (
        Index("uq_sandbox_profile_default", "is_default", unique=True, postgresql_where=text("is_default")),
        CheckConstraint("build_status IN ('none', 'building', 'ready', 'failed')", name="build_status"),
        CheckConstraint("cpu_millicores > 0", name="cpu"),
        CheckConstraint("memory_mib > 0", name="memory"),
        CheckConstraint("pids_limit > 0", name="pids"),
    )

    def __repr__(self) -> str:
        return f"{self.name} ({self.build_status})"


class SandboxInstance(Base, TimestampMixin):
    """One container, serving one conversation."""

    __tablename__ = "sandbox_instance"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversation.id", ondelete="CASCADE"))
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("sandbox_profile.id"), default=None)

    image_digest: Mapped[str | None] = mapped_column(String(200), default=None)
    driver: Mapped[str] = mapped_column(String(30), default="docker")
    runner_id: Mapped[str | None] = mapped_column(String(100), default=None)
    endpoint: Mapped[str | None] = mapped_column(String(300), default=None)
    container_id: Mapped[str | None] = mapped_column(String(100), default=None)

    state: Mapped[str] = mapped_column(String(20), default=InstanceState.CREATING.value)
    key_generation: Mapped[int] = mapped_column(default=0)
    lease_generation: Mapped[int] = mapped_column(default=0)
    gateway_lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    __table_args__ = (
        Index(
            "uq_sandbox_instance_active",
            "conversation_id",
            unique=True,
            postgresql_where=text("state IN ('creating', 'running', 'stopping')"),
        ),
        Index("ix_sandbox_instance_state", "state"),
        CheckConstraint("state IN ('creating', 'running', 'stopping', 'removed', 'failed')", name="state"),
    )

    def __repr__(self) -> str:
        return f"{self.conversation_id} ({self.state}, generation {self.key_generation})"
