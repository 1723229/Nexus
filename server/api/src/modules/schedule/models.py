"""Schedule domain: cron jobs, each run of them, and why a job was switched off.

A run is identified by its job and its tick, so a late or repeated poll lands one row. Only
cron triggers exist today; trigger_type stays a column so another kind can be added.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import SoftDeleteMixin, TimestampMixin
from ...infrastructure.database.session import Base

MANUAL_TICK_PREFIX = "manual:"


class OverlapPolicy(StrEnum):
    """What a due job does while its previous run is still going."""

    SKIP = "skip"
    ALLOW = "allow"


class ExecutionStatus(StrEnum):
    """Where one run stands."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class ScheduleJob(Base, TimestampMixin, SoftDeleteMixin):
    """A prompt sent to a new conversation each time its cron expression comes due."""

    __tablename__ = "schedule_job"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    owner_id: Mapped[int] = mapped_column(ForeignKey("user_account.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    cron: Mapped[str] = mapped_column(String(100))
    prompt: Mapped[str] = mapped_column(Text)

    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="RESTRICT"), default=None, index=True)
    sandbox_profile_id: Mapped[int | None] = mapped_column(ForeignKey("sandbox_profile.id"), default=None)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    trigger_type: Mapped[str] = mapped_column(String(20), default="cron")
    overlap_policy: Mapped[str] = mapped_column(String(20), default=OverlapPolicy.SKIP.value)
    enabled: Mapped[bool] = mapped_column(default=True)

    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    disabled_reason: Mapped[str | None] = mapped_column(String(100), default=None)
    disabled_detail: Mapped[str | None] = mapped_column(Text, default=None)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    __table_args__ = (
        Index("uq_schedule_job_owner_name", "owner_id", "name", unique=True, postgresql_where=text("is_deleted = false")),
        Index(
            "ix_schedule_job_due",
            "next_run_at",
            "id",
            postgresql_where=text("enabled AND NOT is_deleted AND trigger_type = 'cron'"),
        ),
        CheckConstraint("trigger_type IN ('cron')", name="trigger_type"),
        CheckConstraint("overlap_policy IN ('skip', 'allow')", name="overlap_policy"),
    )

    def __repr__(self) -> str:
        return f"{self.name} ({self.cron})"


class ScheduleExecution(Base, TimestampMixin):
    """One run of a job, named by the tick it answered."""

    __tablename__ = "schedule_execution"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    job_id: Mapped[int] = mapped_column(ForeignKey("schedule_job.id", ondelete="CASCADE"), index=True)
    tick: Mapped[str] = mapped_column(String(100))

    conversation_id: Mapped[str | None] = mapped_column(ForeignKey("conversation.id", ondelete="SET NULL"), default=None)
    # Snapshot kept until the sandbox acknowledges the first message.
    dispatch_prompt: Mapped[str | None] = mapped_column(Text, default=None)
    status: Mapped[str] = mapped_column(String(20), default=ExecutionStatus.QUEUED.value)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    __table_args__ = (
        UniqueConstraint("job_id", "tick"),
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed', 'skipped', 'cancelled')", name="status"),
    )

    def __repr__(self) -> str:
        return f"job={self.job_id} {self.tick} {self.status}"


class ScheduleDisableEvent(Base, TimestampMixin):
    """A job being switched off, by the system or by its owner, and why."""

    __tablename__ = "schedule_disable_event"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    job_id: Mapped[int] = mapped_column(ForeignKey("schedule_job.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(20))

    execution_id: Mapped[int | None] = mapped_column(ForeignKey("schedule_execution.id", ondelete="SET NULL"), default=None)
    detail: Mapped[str | None] = mapped_column(Text, default=None)

    __table_args__ = (CheckConstraint("source IN ('system', 'user')", name="source"),)

    def __repr__(self) -> str:
        return f"job={self.job_id} {self.source}: {self.reason}"
