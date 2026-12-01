"""Stopping a schedule that keeps failing.

Two rules, read from the job's most recent ended executions (ported from the automation project,
openhands/automation/utils/unhealthy.py):

1. The last few runs all failed for a reason that a retry cannot change (no credential, a provider that is not there, a
   refusal of the same prompt).  Unambiguous, so it fires without waiting.
2. The last N runs all failed and none has succeeded for a while.  The window keeps a schedule that failed through an outage
   from being stopped for it.

Counting starts again after the newest stop, so a job that the owner turned back on is not stopped by the failures that
stopped it.  Cancelled and skipped runs are neither failures nor successes and are not counted.  The check runs in the
transaction that ends a turn (see session/ending.py), so a schedule is stopped before the next poll can fire it again.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import get_settings
from .models import ScheduleDisableEvent, ScheduleExecution, ScheduleJob
from .scheduler import disable

TOO_MANY_FAILURES = "too_many_failures"
SOURCE_PERMANENT = "consecutive_permanent_failures"
SOURCE_CONSECUTIVE = "consecutive_failures"

PERMANENT_CODES = frozenset(
    {"acp_auth_required", "usage_policy_refusal", "provider_unavailable", "credential_error", "acp_spawn_error"}
)
"""Error codes of a turn that the same configuration will meet again."""

_ENDED = ("succeeded", "failed")


def _leading_failures(runs: Sequence[ScheduleExecution]) -> int:
    count = 0
    for run in runs:
        if run.status != "failed":
            break
        count += 1
    return count


def _leading_permanent(runs: Sequence[ScheduleExecution]) -> int:
    count = 0
    for run in runs:
        if run.status != "failed" or run.error_code not in PERMANENT_CODES:
            break
        count += 1
    return count


def _hours(hours: float) -> str:
    return f"{round(hours)} hours" if hours < 48 else f"{round(hours / 24)} days"


async def maybe_disable_unhealthy(db: AsyncSession, job_id: int, *, now: datetime | None = None) -> bool:
    """Stop the job if either rule has fired; True when this call stopped it.  The caller commits."""
    moment = now or datetime.now(UTC)
    settings = get_settings()
    permanent = max(settings.SCHEDULE_FAILURE_DISABLE_THRESHOLD, 0)
    consecutive = max(settings.SCHEDULE_CONSECUTIVE_FAILURE_DISABLE_THRESHOLD, 0)
    limit = max(permanent, consecutive)
    if limit == 0:
        return False
    job = await db.get(ScheduleJob, job_id)
    if job is None or not job.enabled:
        return False

    boundary = await db.scalar(select(func.max(ScheduleDisableEvent.created_at)).where(ScheduleDisableEvent.job_id == job_id))
    statement = select(ScheduleExecution).where(ScheduleExecution.job_id == job_id, ScheduleExecution.status.in_(_ENDED))
    if boundary is not None:
        statement = statement.where(ScheduleExecution.created_at > boundary)
    runs = list(
        await db.scalars(statement.order_by(ScheduleExecution.created_at.desc(), ScheduleExecution.id.desc()).limit(limit))
    )
    if not runs:
        return False

    newest = runs[0]
    if permanent > 0 and _leading_permanent(runs) >= permanent:
        count = _leading_permanent(runs)
        message = f"The last {count} runs failed with {newest.error_code}, which needs a change to the configuration."
        return await disable(
            db,
            job,
            TOO_MANY_FAILURES,
            SOURCE_PERMANENT,
            message,
            {"rule": SOURCE_PERMANENT, "threshold": permanent, "count": count, "error_code": newest.error_code},
            now=moment,
            execution_id=newest.id,
        )
    if consecutive > 0 and _leading_failures(runs) >= consecutive:
        since = moment - timedelta(hours=settings.SCHEDULE_FAILURE_WINDOW_HOURS)
        if boundary is not None:
            since = max(since, boundary if boundary.tzinfo else boundary.replace(tzinfo=UTC))
        succeeded = await db.scalar(
            select(ScheduleExecution.id)
            .where(
                ScheduleExecution.job_id == job_id,
                ScheduleExecution.status == "succeeded",
                ScheduleExecution.finished_at > since,
            )
            .limit(1)
        )
        if succeeded is None:
            count = _leading_failures(runs)
            window = settings.SCHEDULE_FAILURE_WINDOW_HOURS
            message = f"The last {count} runs all failed and none has succeeded in {_hours(window)}."
            return await disable(
                db,
                job,
                TOO_MANY_FAILURES,
                SOURCE_CONSECUTIVE,
                message,
                {"rule": SOURCE_CONSECUTIVE, "threshold": consecutive, "count": count, "window_hours": window},
                now=moment,
                execution_id=newest.id,
            )
    return False
