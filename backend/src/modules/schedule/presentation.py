"""What a client sees of a schedule: its record and what its executions say about it, in the shape the chat client reads.

The counts, the last run and the runs in flight are read from the execution rows, not stored on the job, so they cannot
disagree with them.  Three queries cover any number of jobs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import get_settings
from ..session.models import SessionTurn
from .cron import next_fire
from .models import IN_FLIGHT, ScheduleExecution, ScheduleJob

RUN_STATUS = {
    "queued": "started",
    "running": "started",
    "succeeded": "success",
    "failed": "error",
    "cancelled": "interrupted",
}


@dataclass(slots=True)
class LastRun:
    status: str
    fired_at: datetime
    conversation_id: int | None
    error: str | None


@dataclass(slots=True)
class Summary:
    run_count: int = 0
    failure_count: int = 0
    last: LastRun | None = None
    in_flight: list[int] = field(default_factory=list)


def run_status(execution_status: str, error_code: str | None) -> str:
    if execution_status == "skipped":
        return "skipped_overlap" if error_code == "overlap" else "interrupted"
    return RUN_STATUS.get(execution_status, "interrupted")


async def summaries(db: AsyncSession, job_ids: list[int]) -> dict[int, Summary]:
    result = {job_id: Summary() for job_id in job_ids}
    if not job_ids:
        return result
    counts = await db.execute(
        select(
            ScheduleExecution.job_id,
            func.count().filter(ScheduleExecution.status != "skipped"),
            func.sum(case((ScheduleExecution.status == "failed", 1), else_=0)),
        )
        .where(ScheduleExecution.job_id.in_(job_ids))
        .group_by(ScheduleExecution.job_id)
    )
    for job_id, runs, failures in counts:
        result[job_id].run_count, result[job_id].failure_count = int(runs), int(failures or 0)
    latest = await db.execute(
        select(ScheduleExecution, SessionTurn.conversation_id)
        .outerjoin(SessionTurn, SessionTurn.id == ScheduleExecution.turn_id)
        .where(ScheduleExecution.job_id.in_(job_ids))
        .distinct(ScheduleExecution.job_id)
        .order_by(ScheduleExecution.job_id, ScheduleExecution.created_at.desc(), ScheduleExecution.id.desc())
    )
    for execution, conversation_id in latest:
        result[execution.job_id].last = LastRun(
            status=run_status(execution.status, execution.error_code),
            fired_at=execution.started_at or execution.created_at,
            conversation_id=conversation_id,
            error=execution.error_message,
        )
    running = await db.execute(
        select(ScheduleExecution.job_id, SessionTurn.conversation_id)
        .join(SessionTurn, SessionTurn.id == ScheduleExecution.turn_id)
        .where(ScheduleExecution.job_id.in_(job_ids), ScheduleExecution.status.in_(IN_FLIGHT))
        .order_by(ScheduleExecution.id)
    )
    for job_id, conversation_id in running:
        result[job_id].in_flight.append(conversation_id)
    return result


def _cadence(expression: str) -> dict[str, object]:
    """The structured cadence the dialog edits when the expression has one of its shapes, the raw expression otherwise."""
    cadence: dict[str, object] = {"frequency": "cron", "expression": expression}
    fields = expression.split()
    if len(fields) != 5:
        return cadence
    minute, hour, day, month, weekday = fields
    if hour == "*" and day == "*" and month == "*" and weekday == "*" and minute.isdigit():
        return {"frequency": "hourly", "hour": 0, "minute": int(minute)}
    if hour.isdigit() and minute.isdigit() and day == "*" and month == "*":
        if weekday == "*":
            return {"frequency": "daily", "hour": int(hour), "minute": int(minute)}
        if weekday == "1-5":
            return {"frequency": "weekdays", "hour": int(hour), "minute": int(minute)}
        if weekday.replace(",", "").isdigit():
            days = [int(value) for value in weekday.split(",")]
            return {"frequency": "weekly", "hour": int(hour), "minute": int(minute), "daysOfWeek": days}
    return cadence


def native_schedule(job: ScheduleJob, summary: Summary, *, now: datetime | None = None) -> dict[str, object]:
    moment = now or datetime.now(UTC)
    next_run: str | None = None
    if job.enabled:
        try:
            next_run = next_fire(job.cron, job.timezone, moment).isoformat()
        except (ValueError, KeyError):
            next_run = None
    last = summary.last
    shown: dict[str, object] = {
        "id": str(job.id),
        "user": str(job.created_by),
        "name": job.name,
        "prompt": job.prompt,
        "cadence": _cadence(job.cron),
        "timezone": job.timezone,
        "chatProjectId": str(job.project_id),
        "provider": job.provider if job.provider_explicit else get_settings().ACP_DEFAULT_PROVIDER,
        "agent_id": f"agent_{job.agent_id}" if job.agent_id is not None else None,
        "target": "new",
        "enabled": job.enabled,
        "overlapPolicy": job.overlap_policy,
        "runCount": summary.run_count,
        "failureCount": summary.failure_count,
        "inFlight": [{"conversationId": str(conversation_id)} for conversation_id in summary.in_flight],
        "createdAt": job.created_at.isoformat() if job.created_at else None,
        "updatedAt": job.updated_at.isoformat() if job.updated_at else None,
        "configRevision": job.config_revision,
    }
    if job.disabled_reason is not None:
        shown["disabledReason"] = job.disabled_reason
        shown["disabledDetail"] = job.disabled_detail
    if next_run is not None:
        shown["nextRunAt"] = next_run
    if last is not None:
        run: dict[str, object] = {"status": last.status, "firedAt": last.fired_at.isoformat()}
        if last.conversation_id is not None:
            run["conversationId"] = str(last.conversation_id)
        if last.error:
            run["error"] = last.error
        shown["lastRun"] = run
    return shown
