"""Polling for the jobs that are due: one execution row per fire, under a row lock, so two schedulers fire a job once.

The core is ported from the automation project (openhands/automation/scheduler.py).  Kept: the batch is read FOR UPDATE SKIP
LOCKED so concurrent schedulers split the work, every job read gets ``last_polled_at`` so a large table is walked fairly
instead of re-reading the same first rows, a job is due when a fire time has passed since its last trigger (a scheduler that
was down fires what it missed once, and a new job does not catch up on the past), and an expression that can no longer be
evaluated stops the job instead of failing every poll.  Changed: it creates ``ScheduleExecution`` rows and returns their ids
for the taskiq task to run, the tick is the fire time so a repeat is stopped by the unique constraint, and a fire while the
job's last run is still in flight is recorded as skipped when the job's overlap policy says skip.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfoNotFoundError

from croniter import CroniterBadDateError, CroniterBadTypeRangeError, CroniterError
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..session.journal import SessionFactory
from .cron import is_due, prev_fire
from .models import IN_FLIGHT, OVERLAP_SKIP, ScheduleDisableEvent, ScheduleExecution, ScheduleJob

logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 50
POLL_INTERVAL_SECONDS = 60
"""A job read less than this long ago is left for the next round, which is what makes a big table rotate."""

REDISPATCH_AFTER_SECONDS = 120
"""An execution that has been queued this long lost its message: the broker was down when it was sent."""
LOST_AFTER_SECONDS = 600
"""An execution that started this long ago and made no turn was lost with the process that was making it."""

INVALID_SCHEDULE = "invalid_schedule"
SKIPPED_OVERLAP = "overlap"
LOST = "lost"

_UNEVALUABLE = (CroniterError, CroniterBadTypeRangeError, CroniterBadDateError, ZoneInfoNotFoundError, ValueError)


@dataclass(frozen=True, slots=True)
class Fire:
    """An execution the poll queued: what the task that runs it is addressed by."""

    execution_id: int
    job_id: int
    tick: str


def _aware(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


async def disable(
    db: AsyncSession,
    job: ScheduleJob,
    reason: str,
    source: str,
    message: str,
    detail: dict[str, object],
    *,
    now: datetime,
    execution_id: int | None = None,
) -> bool:
    """Stop a job on the system's account: the state, the executions waiting for it and the event that marks the moment.

    Compare-and-swap on ``enabled``, so two processes stopping one job record it once.
    """
    stopped = await db.execute(
        update(ScheduleJob)
        .where(ScheduleJob.id == job.id, ScheduleJob.enabled.is_(True))
        .values(enabled=False, disabled_reason=reason, disabled_detail=message, disabled_at=now)
        .execution_options(synchronize_session=False)
    )
    if stopped.rowcount == 0:  # type: ignore[attr-defined]
        return False
    job.enabled, job.disabled_reason, job.disabled_detail, job.disabled_at = False, reason, message, now
    await skip_waiting(db, job.id, reason=f"The schedule was stopped: {message}", now=now)
    event = ScheduleDisableEvent(
        job_id=job.id, reason=reason, source=source, detail=json.dumps(detail, default=str), execution_id=execution_id
    )
    event.created_at = now
    db.add(event)
    logger.warning("schedule %s stopped (%s): %s", job.id, source, message)
    return True


async def skip_waiting(db: AsyncSession, job_id: int, *, reason: str, now: datetime) -> int:
    """End the executions of a job that no worker has picked up yet, as skipped."""
    skipped = await db.execute(
        update(ScheduleExecution)
        .where(ScheduleExecution.job_id == job_id, ScheduleExecution.status == "queued")
        .values(status="skipped", error_code="job_stopped", error_message=reason, finished_at=now)
        .execution_options(synchronize_session=False)
    )
    return int(skipped.rowcount)  # type: ignore[attr-defined]


async def _in_flight(db: AsyncSession, job_id: int) -> bool:
    found = await db.scalar(
        select(ScheduleExecution.id).where(ScheduleExecution.job_id == job_id, ScheduleExecution.status.in_(IN_FLIGHT)).limit(1)
    )
    return found is not None


async def _fire(db: AsyncSession, job: ScheduleJob, fired_at: datetime, now: datetime) -> ScheduleExecution | None:
    """The execution row of one fire, or None when that fire already has one (another scheduler, or a manual run's twin)."""
    skipped = job.overlap_policy == OVERLAP_SKIP and await _in_flight(db, job.id)
    execution = ScheduleExecution(job_id=job.id, tick=fired_at.isoformat(), status="skipped" if skipped else "queued")
    execution.created_at = now
    if skipped:
        execution.error_code, execution.error_message, execution.finished_at = (
            SKIPPED_OVERLAP,
            "The previous run was still going",
            now,
        )
    try:
        async with db.begin_nested():
            db.add(execution)
            await db.flush()
    except IntegrityError:
        return None
    return execution


async def poll_and_schedule(
    session_factory: SessionFactory, *, batch_size: int = DEFAULT_BATCH_SIZE, now: datetime | None = None
) -> list[Fire]:
    """Fire the jobs that are due; the executions that are queued to run (skipped ones are not among them)."""
    moment = now or datetime.now(UTC)
    threshold = moment - timedelta(seconds=POLL_INTERVAL_SECONDS)
    queued: list[Fire] = []
    async with session_factory() as db:
        jobs = list(
            await db.scalars(
                select(ScheduleJob)
                .where(
                    ScheduleJob.enabled.is_(True),
                    or_(ScheduleJob.last_polled_at.is_(None), ScheduleJob.last_polled_at < threshold),
                )
                .order_by(ScheduleJob.last_polled_at.asc().nulls_first(), ScheduleJob.id)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        for job in jobs:
            job.last_polled_at = moment
            try:
                if not is_due(job.cron, job.timezone, moment, job.last_triggered_at, job.created_at):
                    continue
                fired_at = prev_fire(job.cron, job.timezone, moment)
            except _UNEVALUABLE as error:
                await disable(
                    db,
                    job,
                    INVALID_SCHEDULE,
                    "invalid_schedule",
                    f"The schedule cannot be evaluated: {error}",
                    {"cron": job.cron, "timezone": job.timezone},
                    now=moment,
                )
                continue
            job.last_triggered_at = fired_at
            execution = await _fire(db, job, fired_at, moment)
            if execution is not None and execution.status == "queued":
                queued.append(Fire(execution.id, job.id, execution.tick))
        await db.commit()
    return queued


async def stalled(session_factory: SessionFactory, *, now: datetime | None = None) -> list[tuple[int, str]]:
    """What the poll must put right: executions to send again, and executions to fail as lost.

    Returns the (job id, tick) of the queued ones that are old enough to have lost their message.  The lost ones, started
    and without a turn long after, are failed here.
    """
    moment = now or datetime.now(UTC)
    async with session_factory() as db:
        lost = await db.execute(
            update(ScheduleExecution)
            .where(
                ScheduleExecution.status == "running",
                ScheduleExecution.turn_id.is_(None),
                ScheduleExecution.started_at < moment - timedelta(seconds=LOST_AFTER_SECONDS),
            )
            .values(status="failed", error_code=LOST, error_message="The run was lost before it started", finished_at=moment)
            .execution_options(synchronize_session=False)
        )
        waiting = await db.execute(
            select(ScheduleExecution.job_id, ScheduleExecution.tick).where(
                ScheduleExecution.status == "queued",
                ScheduleExecution.created_at < moment - timedelta(seconds=REDISPATCH_AFTER_SECONDS),
            )
        )
        rows = [(row.job_id, row.tick) for row in waiting]
        if lost.rowcount:  # type: ignore[attr-defined]
            await db.commit()
    return rows
