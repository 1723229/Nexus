"""The scheduled work of the schedule: find the due tasks, start their runs, and close the ones that ended."""

from datetime import UTC, datetime, timedelta

import httpx

from ...infrastructure.logging import get_logger
from ...infrastructure.taskiq.brokers import default_broker
from ...infrastructure.taskiq.deps import DBSession
from ..conversation.tasks import _get_driver
from .launcher import make_launcher
from .poller import give_up_on_lost_runs, poll, settle, start_queued

logger = get_logger()

TICK_TASK_NAME = "schedule:run_due_tasks"

TICK_CRON = "* * * * *"
"""Every minute, the finest a cron schedule gives, so a task fires within a minute of its time."""

LOST_AFTER = timedelta(minutes=15)
"""How long a run may be handed out without a conversation before it counts as lost with its process."""

START_TIMEOUT_SECONDS = 120


@default_broker.task(task_name=TICK_TASK_NAME, schedule=[{"cron": TICK_CRON}])
async def run_due_tasks(db: DBSession) -> dict[str, int]:
    """Queue what is due, start what is queued, close what ended; answers what each step did."""
    polled = await poll(db, now=datetime.now(UTC))
    async with httpx.AsyncClient(timeout=START_TIMEOUT_SECONDS) as client:
        started = await start_queued(db, launch=make_launcher(driver=_get_driver(), client=client))
    now = datetime.now(UTC)
    closed = await settle(db, now=now)
    lost = await give_up_on_lost_runs(db, now=now, after=LOST_AFTER)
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
