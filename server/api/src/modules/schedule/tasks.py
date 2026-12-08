"""The scheduled work of the schedule: find the due tasks, start their runs, and close the ones that ended."""

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import and_, or_, select

from ...infrastructure.config.settings import settings
from ...infrastructure.logging import get_logger
from ...infrastructure.taskiq.brokers import default_broker
from ...infrastructure.taskiq.deps import DBSession
from ..conversation.status_sync import sync_status
from ..conversation.tasks import _get_driver
from .launcher import make_launcher
from .models import ExecutionStatus, ScheduleExecution, ScheduleJob
from .poller import give_up_on_lost_runs, poll, settle, start_queued

logger = get_logger()

TICK_TASK_NAME = "schedule:run_due_tasks"

TICK_CRON = "* * * * *"
"""Every minute, the finest a cron schedule gives, so a task fires within a minute of its time."""

LOST_AFTER = timedelta(minutes=15)
"""How long a claim or an unconfirmed dispatch can remain open after its worker stops."""

START_TIMEOUT_SECONDS = 120


@default_broker.task(task_name=TICK_TASK_NAME, schedule=[{"cron": TICK_CRON}])
async def run_due_tasks(db: DBSession) -> dict[str, int]:
    """Queue what is due, start what is queued, close what ended; answers what each step did."""
    now = datetime.now(UTC)
    async with httpx.AsyncClient(timeout=START_TIMEOUT_SECONDS) as client:
        due_runs = (
            select(ScheduleExecution.conversation_id)
            .join(ScheduleJob, ScheduleJob.id == ScheduleExecution.job_id)
            .where(
                ScheduleExecution.status == ExecutionStatus.RUNNING.value,
                or_(
                    ScheduleExecution.dispatch_prompt.is_not(None),
                    and_(
                        ScheduleJob.enabled.is_(True),
                        ScheduleJob.is_deleted.is_(False),
                        or_(ScheduleJob.next_run_at.is_(None), ScheduleJob.next_run_at <= now),
                    ),
                ),
            )
        )
        # The regular status task is also fired each minute, with no ordering
        # guarantee relative to this task. Refresh the runs that affect this tick.
        await sync_status(db, client=client, master_key=settings.SECRET_KEY, only=due_runs)
        closed = await settle(db, now=now)
        lost = await give_up_on_lost_runs(db, now=now, after=LOST_AFTER, include_dispatches=False)
        polled = await poll(db, now=now)
        started = await start_queued(db, launch=make_launcher(driver=_get_driver(), client=client))
    closed += await settle(db, now=datetime.now(UTC))
    lost += await give_up_on_lost_runs(db, now=datetime.now(UTC), after=LOST_AFTER)
    if polled.queued or polled.disabled or started or closed or lost:
        logger.info(
            "schedule: queued %d, skipped %d, switched off %d, started %d, closed %d, lost %d",
            len(polled.queued),
            polled.skipped,
            len(polled.disabled),
            started,
            closed,
            lost,
        )

    return {"queued": len(polled.queued), "started": started, "closed": closed, "lost": lost}
