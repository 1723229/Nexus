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
    memory_mib: Mapped[int | None] = mapped_column(default=None)
    cpu_millicores: Mapped[int | None] = mapped_column(default=None)
    pids_limit: Mapped[int | None] = mapped_column(default=None)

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


class SandboxQuota(Base, TimestampMixin):
    """What sandboxes may use: one row for the platform, and an optional row for a user.

    The platform row holds the host-wide numbers; a user row overrides only what is set on it, and
    everything it leaves ``None`` is the platform's. The limits that are per sandbox (memory, CPU, pids) are
    ceilings: a profile may ask for less, never more.
    """

    __tablename__ = "sandbox_quota"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    scope: Mapped[str] = mapped_column(String(10))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("user_account.id", ondelete="CASCADE"), default=None)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("user_account.id", ondelete="SET NULL"), default=None)

    max_per_user: Mapped[int | None] = mapped_column(default=None)
    memory_mib: Mapped[int | None] = mapped_column(default=None)
    cpu_millicores: Mapped[int | None] = mapped_column(default=None)
    pids_limit: Mapped[int | None] = mapped_column(default=None)

    max_live: Mapped[int | None] = mapped_column(default=None)
    idle_minutes: Mapped[int | None] = mapped_column(default=None)
    retain_days: Mapped[int | None] = mapped_column(default=None)
    planning_memory_mib: Mapped[int | None] = mapped_column(default=None)
    reserve_percent: Mapped[int | None] = mapped_column(default=None)

    __table_args__ = (
        CheckConstraint("scope IN ('platform', 'user')", name="scope"),
        CheckConstraint(
            "(scope = 'platform' AND user_id IS NULL) OR (scope = 'user' AND user_id IS NOT NULL)", name="scope_owner"
        ),
        CheckConstraint(
            "scope = 'platform' OR (max_live IS NULL AND idle_minutes IS NULL AND retain_days IS NULL "
            "AND planning_memory_mib IS NULL AND reserve_percent IS NULL)",
            name="user_overrides",
        ),
        CheckConstraint("max_per_user IS NULL OR max_per_user >= 0", name="max_per_user"),
        CheckConstraint("memory_mib IS NULL OR memory_mib > 0", name="memory"),
        CheckConstraint("cpu_millicores IS NULL OR cpu_millicores > 0", name="cpu"),
        CheckConstraint("pids_limit IS NULL OR pids_limit > 0", name="pids"),
        CheckConstraint("max_live IS NULL OR max_live >= 0", name="max_live"),
        CheckConstraint("idle_minutes IS NULL OR idle_minutes > 0", name="idle"),
        CheckConstraint("retain_days IS NULL OR retain_days > 0", name="retain"),
        CheckConstraint("planning_memory_mib IS NULL OR planning_memory_mib > 0", name="planning_memory"),
        CheckConstraint("reserve_percent IS NULL OR reserve_percent BETWEEN 0 AND 99", name="reserve_percent"),
        Index("uq_sandbox_quota_platform", "scope", unique=True, postgresql_where=text("scope = 'platform'")),
        Index("uq_sandbox_quota_user", "user_id", unique=True, postgresql_where=text("scope = 'user'")),
    )

    def __repr__(self) -> str:
        return f"quota ({self.scope}{'' if self.user_id is None else f' {self.user_id}'})"


class EventKind(StrEnum):
    """What a sandbox event records."""

    CREATED = "created"
    QUOTA_CHANGED = "quota_changed"
    STOPPED_BY_ADMIN = "stopped_by_admin"
    STOPPED_BY_USER = "stopped_by_user"
    DELETED = "deleted"
    RECLAIMED_IDLE = "reclaimed_idle"
    RECLAIMED_QUOTA = "reclaimed_quota"
    RECONCILE_REMOVED = "reconcile_removed"
    RECONCILE_ORPHAN_STOPPED = "reconcile_orphan_stopped"
    START_FAILED = "start_failed"
    CLEANUP_REMOVED_DIRS = "cleanup_removed_dirs"


class SandboxEvent(Base):
    """One thing that happened to the sandboxes or to the rules they run under, for an administrator to read back."""

    __tablename__ = "sandbox_event"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    kind: Mapped[str] = mapped_column(String(40))
    actor_type: Mapped[str] = mapped_column(String(10))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("user_account.id", ondelete="SET NULL"), default=None)
    conversation_id: Mapped[str | None] = mapped_column(String(64), default=None)
    instance_id: Mapped[int | None] = mapped_column(default=None)
    detail: Mapped[dict] = mapped_column(JSONB, default_factory=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), default=None, init=False
    )

    __table_args__ = (
        CheckConstraint("actor_type IN ('system', 'admin', 'user')", name="actor_type"),
        Index("ix_sandbox_event_created_at", "created_at"),
        Index("ix_sandbox_event_conversation_id", "conversation_id"),
    )

    def __repr__(self) -> str:
        return f"{self.kind} by {self.actor_type}"
