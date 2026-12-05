"""The scheduled reclaim of sandboxes nobody is using."""

from datetime import timedelta

import httpx

from ...infrastructure.config.settings import settings
from ...infrastructure.logging import get_logger
from ...infrastructure.sandbox.docker_driver import DockerSandboxDriver, clear_directory
from ...infrastructure.taskiq.brokers import default_broker
from ...infrastructure.taskiq.deps import DBSession
from .cleanup import remove_expired
from .reaper import EngineCheck, reclaim_idle
from .reconciler import reconcile
from .status_sync import sync_status

logger = get_logger()

RECLAIM_TASK_NAME = "conversation:reclaim_idle_sandboxes"

RECLAIM_CRON = "* * * * *"
"""When the scheduler enqueues the reclaim: every minute, so an idle sandbox goes soon after the threshold."""

RECONCILE_TASK_NAME = "conversation:reconcile_sandboxes"

RECONCILE_CRON = "* * * * *"
"""When the scheduler enqueues the reconcile: every minute, the finest a cron schedule gives (4.4 asks for 15 seconds)."""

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
    """Stop the sandboxes idle for longer than ``SANDBOX_IDLE_MINUTES``, and answer how many were taken.

    Each candidate's engine is asked for the conversation's status first; one that is busy, unreachable or
    does not know the conversation keeps its sandbox.
    """
    async with httpx.AsyncClient(timeout=ENGINE_TIMEOUT_SECONDS) as client:
        taken = await reclaim_idle(
            db,
            driver=_get_driver(),
            idle_for=timedelta(minutes=settings.SANDBOX_IDLE_MINUTES),
            check=EngineCheck(client=client, master_key=settings.SECRET_KEY),
        )
    if taken:
        logger.info(f"Reclaimed {taken} idle sandbox(es)")

    return taken


@default_broker.task(task_name=RECONCILE_TASK_NAME, schedule=[{"cron": RECONCILE_CRON}])
async def reconcile_sandboxes(db: DBSession) -> int:
    """Bring the database and the Docker daemon back in line, and answer how many corrections were made.

    Answers 0 when another worker holds the reconcile lock.
    """
    report = await reconcile(db, driver=_get_driver())
    if report is None:
        return 0

    corrected = len(report.vanished) + len(report.retried) + len(report.orphans)
    if corrected or report.failed:
        logger.info(
            f"Reconciled sandboxes: {len(report.vanished)} vanished, {len(report.retried)} stopped again, "
            f"{len(report.orphans)} orphans stopped, {len(report.failed)} failed"
        )

    return corrected


@default_broker.task(task_name=CLEANUP_TASK_NAME, schedule=[{"cron": CLEANUP_CRON}])
async def remove_expired_directories(db: DBSession) -> int:
    """Remove the directories of conversations and projects deleted more than ``SANDBOX_RETAIN_DAYS`` ago.

    Answers how many directories were removed.
    """
    swept = await remove_expired(
        db,
        settings.SANDBOX_DATA_DIR,
        retention=timedelta(days=settings.SANDBOX_RETAIN_DAYS),
        clear=lambda directory: clear_directory(str(directory), settings.SANDBOX_IMAGE),
    )
    removed = len(swept.sessions) + len(swept.projects)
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
