"""The background work on sandboxes: reclaiming idle ones, reconciling with Docker, copying status, clearing old directories."""

import asyncio
from contextlib import suppress
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from taskiq import TaskiqState
from taskiq.events import TaskiqEvents

from ...infrastructure.config.settings import settings
from ...infrastructure.logging import get_logger
from ...infrastructure.sandbox.docker_driver import DockerSandboxDriver, clear_directory
from ...infrastructure.taskiq.brokers import default_broker
from ...infrastructure.taskiq.deps import DBSession, get_taskiq_session_factory
from ..sandbox.driver import SandboxDriver
from ..sandbox.events import record
from ..sandbox.models import EventKind, SandboxEvent
from ..sandbox.quota import limits
from .cleanup import remove_expired
from .reaper import EngineCheck, reclaim_idle
from .reconciler import reconcile
from .status_sync import sync_status

logger = get_logger()

RECLAIM_TASK_NAME = "conversation:reclaim_idle_sandboxes"

RECLAIM_CRON = "* * * * *"
"""When the scheduler enqueues the reclaim: every minute, so an idle sandbox goes soon after the threshold."""

SYNC_TASK_NAME = "conversation:sync_status"

SYNC_CRON = "* * * * *"
"""When the scheduler enqueues the status copy: every minute, so the sidebar and the schedule are at most a minute behind."""

CLEANUP_TASK_NAME = "conversation:remove_expired_directories"

CLEANUP_CRON = "17 3 * * *"
"""When the scheduler enqueues the directory cleanup: once a day, at a quiet hour."""

ENGINE_TIMEOUT_SECONDS = 10
"""How long the reclaim waits for one engine to report its conversation's status."""

_driver: DockerSandboxDriver | None = None


def _get_driver() -> DockerSandboxDriver:
    """The Docker driver this worker stops containers with, made on first use."""
    global _driver
    if _driver is None:
        _driver = DockerSandboxDriver(deployment=settings.SANDBOX_DEPLOYMENT, network=settings.SANDBOX_NETWORK or None)

    return _driver


@default_broker.task(task_name=RECLAIM_TASK_NAME, schedule=[{"cron": RECLAIM_CRON}])
async def reclaim_idle_sandboxes(db: DBSession) -> int:
    """Stop the sandboxes idle for longer than the administrator's idle time, and answer how many were taken.

    Each candidate's engine is asked for the conversation's status first; one that is busy, unreachable or
    does not know the conversation keeps its sandbox.
    """
    held = await limits(db)
    async with httpx.AsyncClient(timeout=ENGINE_TIMEOUT_SECONDS) as client:
        taken = await reclaim_idle(
            db,
            driver=_get_driver(),
            idle_for=timedelta(minutes=held.idle_minutes),
            check=EngineCheck(client=client, master_key=settings.SECRET_KEY),
        )
    if taken:
        logger.info(f"Reclaimed {taken} idle sandbox(es)")

    return taken


async def reconcile_forever(driver: SandboxDriver, sessions: async_sessionmaker[AsyncSession], interval: float) -> None:
    """Reconcile every ``interval`` seconds until cancelled, each pass in a session of its own.

    A pass that fails is logged and the next one still runs: Docker or the database being unreachable
    for a moment must not end the loop, which nothing would start again. Several workers may run this;
    ``reconcile`` takes an advisory lock, so only one pass at a time does anything.
    """
    while True:
        try:
            async with sessions() as db:
                report = await reconcile(db, driver=driver)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("a sandbox reconcile pass failed")
        else:
            if report is not None:
                corrected = len(report.vanished) + len(report.retried) + len(report.orphans)
                if corrected or report.failed:
                    logger.info(
                        f"Reconciled sandboxes: {len(report.vanished)} vanished, {len(report.retried)} stopped again, "
                        f"{len(report.orphans)} orphans stopped, {len(report.failed)} failed"
                    )

        await asyncio.sleep(interval)


_reconciling: asyncio.Task[None] | None = None


@default_broker.on_event(TaskiqEvents.WORKER_STARTUP)
async def start_reconciling(state: TaskiqState) -> None:
    """Start this worker's reconcile loop, on the driver the worker's other sandbox tasks use."""
    global _reconciling
    _reconciling = asyncio.create_task(
        reconcile_forever(_get_driver(), get_taskiq_session_factory(), settings.SANDBOX_RECONCILE_SECONDS)
    )


@default_broker.on_event(TaskiqEvents.WORKER_SHUTDOWN)
async def stop_reconciling(state: TaskiqState) -> None:
    """Cancel the reconcile loop and wait for it, so a pass in flight is not cut off by the engine disposing."""
    global _reconciling
    if _reconciling is None:
        return

    _reconciling.cancel()
    with suppress(asyncio.CancelledError):
        await _reconciling
    _reconciling = None


@default_broker.task(task_name=CLEANUP_TASK_NAME, schedule=[{"cron": CLEANUP_CRON}])
async def remove_expired_directories(db: DBSession) -> int:
    """Remove the directories of conversations and projects deleted more than the retention period ago.

    Answers how many directories were removed.
    """
    held = await limits(db)
    swept = await remove_expired(
        db,
        settings.SANDBOX_DATA_DIR,
        retention=timedelta(days=held.retain_days),
        clear=lambda directory: clear_directory(str(directory), settings.SANDBOX_IMAGE),
    )
    removed = len(swept.sessions) + len(swept.projects)
    await db.execute(delete(SandboxEvent).where(SandboxEvent.created_at < datetime.now(UTC) - timedelta(days=30)))
    if removed:
        record(db, EventKind.CLEANUP_REMOVED_DIRS, conversations=len(swept.sessions), projects=len(swept.projects))
    await db.commit()
    if removed or swept.failed:
        logger.info(
            f"Removed {len(swept.sessions)} conversation and {len(swept.projects)} project directories, "
            f"{len(swept.failed)} failed"
        )

    return removed


@default_broker.task(task_name=SYNC_TASK_NAME, schedule=[{"cron": SYNC_CRON}])
async def sync_conversation_status(db: DBSession) -> int:
    """Copy each running engine's status, title and metrics into its conversation; answers how many rows changed."""
    async with httpx.AsyncClient(timeout=ENGINE_TIMEOUT_SECONDS) as client:
        synced = await sync_status(db, client=client, master_key=settings.SECRET_KEY)
    if synced.changed or synced.unreachable:
        logger.info(f"Synced {synced.changed} conversation(s), {synced.unreachable} sandbox(es) did not answer")

    return synced.changed
