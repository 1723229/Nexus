"""Taskiq entry points for schedules: the poll that fires what is due, and the task that runs one fire.

Schedules need the taskiq scheduler and a worker; nothing else drives the poll, and there is no in-process substitute.  The
poll writes one execution row per fire and sends one message for it; the message names (job, tick), and the claim on the
row decides which worker runs it, so a message delivered twice, or sent again for one that was lost, runs it once.

A message the broker could not take leaves the execution queued.  The next poll sends it again once it has waited long
enough to be called lost, so nothing here falls back to running the fire in the process that polled.
"""

from __future__ import annotations

import logging

from ...infrastructure.database.session import get_session_factory
from ...infrastructure.taskiq.brokers import default_broker
from . import execution, scheduler

logger = logging.getLogger(__name__)


@default_broker.task(task_name="schedules.execute", retry_on_error=True)
async def execute_schedule(job_id: int, tick: str) -> int | None:
    """Run the queued execution of (job, tick); the id of the turn it queued, if it queued one."""
    return await execution.execute(get_session_factory(), job_id, tick)


@default_broker.task(task_name="schedules.poll", schedule=[{"cron": "* * * * *"}])
async def poll_schedules() -> int:
    """Fire the jobs that are due and send the executions that were queued, new and lost; how many messages were sent."""
    factory = get_session_factory()
    pending = [(fire.job_id, fire.tick) for fire in await scheduler.poll_and_schedule(factory)]
    pending.extend(await scheduler.stalled(factory))
    sent = 0
    for job_id, tick in dict.fromkeys(pending):
        try:
            await execute_schedule.kiq(job_id, tick)
        except Exception:
            logger.exception("schedule %s tick %s was not sent; the next poll sends it again", job_id, tick)
            continue
        sent += 1
    return sent
