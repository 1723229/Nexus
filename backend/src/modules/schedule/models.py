from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.config.settings import get_settings
from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base
from ..session import models as session_models  # noqa: F401 - registers session_turns, the target of turn_id

OVERLAP_SKIP = "skip"
OVERLAP_ALLOW = "allow"

IN_FLIGHT = ("queued", "running")
"""The statuses of an execution that has not ended: its turn may still be running."""


class ScheduleJob(Base, TimestampMixin):
    __tablename__ = "schedule_jobs"
    __table_args__ = (
        UniqueConstraint("created_by", "client_request_id", name="uq_schedule_jobs_client_request"),
        Index("ix_schedule_jobs_polling", "enabled", "last_polled_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    project_id: Mapped[int] = mapped_column(ForeignKey("project_definitions.id", ondelete="CASCADE"), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    cron: Mapped[str] = mapped_column(String(256), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    timezone: Mapped[str] = mapped_column(String(80), nullable=False, default="UTC")
    provider: Mapped[str] = mapped_column(
        String(80), nullable=False, default_factory=lambda: get_settings().ACP_DEFAULT_PROVIDER
    )
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agent_definitions.id", ondelete="SET NULL"), default=None)
    provider_explicit: Mapped[bool] = mapped_column(default=False)
    enabled: Mapped[bool] = mapped_column(default=True)
    overlap_policy: Mapped[str] = mapped_column(String(10), nullable=False, default=OVERLAP_SKIP)
    # Bumped by every edit of what a run does, so a client that edits from an old copy is refused instead of overwriting.
    config_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    client_request_id: Mapped[str | None] = mapped_column(String(128), default=None)
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    disabled_reason: Mapped[str | None] = mapped_column(String(40), default=None)
    disabled_detail: Mapped[str | None] = mapped_column(Text, default=None)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class ScheduleExecution(Base, TimestampMixin):
    """One fire of a job.  ``tick`` is the fire time it answers, so a late or repeated poll stores one row."""

    __tablename__ = "schedule_executions"
    __table_args__ = (
        UniqueConstraint("job_id", "tick", name="uq_schedule_executions_job_tick"),
        Index("ix_schedule_executions_job_created", "job_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    job_id: Mapped[int] = mapped_column(ForeignKey("schedule_jobs.id", ondelete="CASCADE"), nullable=False)
    tick: Mapped[str] = mapped_column(String(120), nullable=False)
    # queued, running, then the status of its turn (succeeded, failed, cancelled), or skipped.
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="queued")
    retry_count: Mapped[int] = mapped_column(default=0)
    error_code: Mapped[str | None] = mapped_column(String(100), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    turn_id: Mapped[int | None] = mapped_column(ForeignKey("session_turns.id", ondelete="SET NULL"), default=None)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class ScheduleDisableEvent(Base, TimestampMixin):
    """A job was stopped by the system.  The newest one is where the health rules start counting again."""

    __tablename__ = "schedule_disable_events"
    __table_args__ = (Index("ix_schedule_disable_events_job", "job_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    job_id: Mapped[int] = mapped_column(ForeignKey("schedule_jobs.id", ondelete="CASCADE"), nullable=False)
    reason: Mapped[str] = mapped_column(String(40), nullable=False)
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    execution_id: Mapped[int | None] = mapped_column(ForeignKey("schedule_executions.id", ondelete="SET NULL"), default=None)
