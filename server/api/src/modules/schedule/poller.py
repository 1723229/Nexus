"""Turning due cron jobs into runs, and runs into finished or failed ones.

``poll`` looks at a batch of jobs under ``FOR UPDATE SKIP LOCKED``, so two pollers never take the same job, and
writes one execution per (job, tick): a late or repeated poll finds the row already there. ``start_queued``
hands each queued execution to a launcher, which makes the conversation and sends the prompt. ``settle`` reads
how the conversations ended. Three failures in a row switch a job off, in the same transaction that records why.
Every function takes ``now`` so a test fixes the clock.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..conversation.models import Conversation
from ..conversation.models import ExecutionStatus as ConversationStatus
from ..project.models import Project, ProjectMemberRole
from ..project.policy import RANK, role_of
from ..sandbox.models import InstanceState, SandboxInstance
from ..user.models import User
from .cron import InvalidScheduleError, due_tick, tick_name
from .models import ExecutionStatus, OverlapPolicy, ScheduleDisableEvent, ScheduleExecution, ScheduleJob

logger = logging.getLogger(__name__)

BATCH = 50
"""Jobs looked at per pass; the least recently polled go first, so a long list is taken in turns."""

FAILURES_TO_DISABLE = 3
"""Consecutive failed runs after which a job is switched off."""

ERROR_MAX = 2000
LAUNCH_LOCK = 7_265_004
"""Two-key advisory locks are scoped to this namespace and a schedule execution id."""

REASON_INVALID = "invalid_schedule"
REASON_FAILING = "consecutive_failures"
REASON_OWNER_LEFT = "owner_left_project"
REASON_READ_ONLY = "project_read_only"
REASON_OWNER_INACTIVE = "owner_inactive"
INACTIVE_DETAIL = "The owner's account is inactive."

STILL_GOING = (ExecutionStatus.QUEUED.value, ExecutionStatus.RUNNING.value)


class TransientLaunchError(Exception):
    """The run could not start for a reason that will pass (no free sandbox); it is skipped, not counted as a failure."""


class LaunchAccessError(Exception):
    """The owner has lost access since the execution was queued."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason


async def _require_project_write(db: AsyncSession, job: ScheduleJob, *, lock: bool) -> None:
    if job.project_id is None:
        return
    if lock:
        # Hold both the project and membership through dispatch so archival and role changes wait.
        await db.execute(select(Project.id).where(Project.id == job.project_id).with_for_update(read=True))
    role = await role_of(db, job.project_id, job.owner_id, lock=lock)
    if role is None:
        raise LaunchAccessError(REASON_OWNER_LEFT, "The owner no longer has access to the project.")
    if RANK[role] < RANK[ProjectMemberRole.MEMBER.value]:
        raise LaunchAccessError(REASON_READ_ONLY, "The owner has read-only access to the project.")


async def require_launch_access(db: AsyncSession, job: ScheduleJob, *, lock_project: bool) -> None:
    active = await db.scalar(
        select(User.id).where(User.id == job.owner_id, User.is_deleted.is_(False)).with_for_update(read=True)
    )
    if active is None:
        raise LaunchAccessError(REASON_OWNER_INACTIVE, INACTIVE_DETAIL)
    await _require_project_write(db, job, lock=lock_project)


Launcher = Callable[[AsyncSession, ScheduleJob], Awaitable[str]]
"""Starts a conversation for the job and sends its prompt; answers the conversation id."""


@dataclass
class Polled:
    """What one poll did."""

    looked_at: int = 0
    queued: list[int] = field(default_factory=list)
    skipped: int = 0
    disabled: list[int] = field(default_factory=list)


async def disable(
    db: AsyncSession,
    job: ScheduleJob,
    reason: str,
    detail: str | None,
    *,
    source: str,
    now: datetime,
    execution_id: int | None = None,
) -> None:
    """Switch the job off and record why, in the caller's transaction."""
    job.enabled = False
    job.disabled_reason = reason
    job.disabled_detail = detail
    job.disabled_at = now
    db.add(ScheduleDisableEvent(job_id=job.id, reason=reason, source=source, execution_id=execution_id, detail=detail))
    await db.flush()


async def _overlapping(db: AsyncSession, job: ScheduleJob) -> bool:
    found = await db.scalar(
        select(func.count())
        .select_from(ScheduleExecution)
        .where(ScheduleExecution.job_id == job.id, ScheduleExecution.status.in_(STILL_GOING))
    )

    return bool(found)


async def poll(db: AsyncSession, *, now: datetime) -> Polled:
    """Create the executions the due jobs owe; nothing is launched here."""
    report = Polled()
    found = await db.execute(
        select(ScheduleJob, User.is_deleted)
        .join(User, User.id == ScheduleJob.owner_id)
        .where(
            ScheduleJob.enabled.is_(True),
            ScheduleJob.is_deleted.is_(False),
            ScheduleJob.trigger_type == "cron",
        )
        .order_by(ScheduleJob.last_polled_at.asc().nulls_first(), ScheduleJob.id)
        .limit(BATCH)
        .with_for_update(of=ScheduleJob, skip_locked=True)
    )
    for job, owner_inactive in found.all():
        report.looked_at += 1
        job.last_polled_at = now
        if owner_inactive:
            await disable(db, job, REASON_OWNER_INACTIVE, INACTIVE_DETAIL, source="system", now=now)
            report.disabled.append(job.id)
            continue
        try:
            tick = due_tick(job.cron, job.timezone, now, last_triggered=job.last_triggered_at, created=job.created_at)
        except InvalidScheduleError as error:
            await disable(db, job, REASON_INVALID, str(error), source="system", now=now)
            report.disabled.append(job.id)
            continue
        if tick is None:
            continue

        try:
            await _require_project_write(db, job, lock=False)
        except LaunchAccessError as error:
            await disable(db, job, error.reason, str(error), source="system", now=now)
            report.disabled.append(job.id)
            continue

        skip = job.overlap_policy == OverlapPolicy.SKIP.value and await _overlapping(db, job)
        made = await db.execute(
            insert(ScheduleExecution)
            .values(
                job_id=job.id,
                tick=tick_name(tick),
                status=ExecutionStatus.SKIPPED.value if skip else ExecutionStatus.QUEUED.value,
                error="The previous run was still going." if skip else None,
                finished_at=now if skip else None,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=["job_id", "tick"])
            .returning(ScheduleExecution.id)
        )
        job.last_triggered_at = tick
        if made.scalar_one_or_none() is None:
            continue
        if skip:
            report.skipped += 1
        else:
            report.queued.append(job.id)
    await db.commit()

    return report


async def _recent_failures_only(db: AsyncSession, job: ScheduleJob) -> bool:
    """Whether the latest finished runs since the job was last switched off all failed, and there are enough of them."""
    since = await db.scalar(select(func.max(ScheduleDisableEvent.created_at)).where(ScheduleDisableEvent.job_id == job.id))
    query = select(ScheduleExecution.status).where(
        ScheduleExecution.job_id == job.id,
        ScheduleExecution.status.in_((ExecutionStatus.SUCCEEDED.value, ExecutionStatus.FAILED.value)),
    )
    if since is not None:
        query = query.where(ScheduleExecution.created_at > since)
    latest = (await db.execute(query.order_by(ScheduleExecution.id.desc()).limit(FAILURES_TO_DISABLE))).scalars().all()

    return len(latest) == FAILURES_TO_DISABLE and all(status == ExecutionStatus.FAILED.value for status in latest)


async def _fail(db: AsyncSession, execution: ScheduleExecution, error: str, now: datetime) -> None:
    execution.status = ExecutionStatus.FAILED.value
    execution.error = error[:ERROR_MAX]
    execution.finished_at = now
    await db.flush()
    job = await db.get(ScheduleJob, execution.job_id)
    if job is not None and job.enabled and await _recent_failures_only(db, job):
        await disable(
            db,
            job,
            REASON_FAILING,
            f"The last {FAILURES_TO_DISABLE} runs failed; the latest: {error[:300]}",
            source="system",
            now=now,
            execution_id=execution.id,
        )


async def _run_one(db: AsyncSession, execution_id: int, launch: Launcher, now: datetime) -> int:
    """Launch one handed-out execution; answers 1 when its conversation started."""
    execution = await db.scalar(
        select(ScheduleExecution)
        .where(
            ScheduleExecution.id == execution_id,
            ScheduleExecution.status == ExecutionStatus.RUNNING.value,
            ScheduleExecution.conversation_id.is_(None),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if execution is None:
        await db.commit()
        return 0

    job = await db.get(ScheduleJob, execution.job_id)
    if job is None or job.is_deleted:
        execution.status = ExecutionStatus.CANCELLED.value
        execution.finished_at = now
        await db.commit()
        return 0

    try:
        await require_launch_access(db, job, lock_project=False)
        conversation_id = await launch(db, job)
    except Exception as error:
        await db.rollback()
        await db.refresh(execution)
        if isinstance(error, LaunchAccessError):
            execution.status = ExecutionStatus.CANCELLED.value
            execution.finished_at = now
            execution.error = str(error)
            current = await db.get(ScheduleJob, execution.job_id, with_for_update=True, populate_existing=True)
            if current is not None and current.enabled:
                await disable(db, current, error.reason, str(error), source="system", now=now)
        elif isinstance(error, TransientLaunchError):
            execution.status = ExecutionStatus.SKIPPED.value
            execution.error = str(error)[:ERROR_MAX]
            execution.finished_at = now
        else:
            logger.warning("scheduled run of job %s failed to start: %s", execution.job_id, type(error).__name__)
            await _fail(db, execution, str(error) or type(error).__name__, now)
    else:
        execution.conversation_id = conversation_id
    started = execution.conversation_id is not None
    await db.commit()

    return int(started)


async def start_queued(db: AsyncSession, *, launch: Launcher, now: datetime | None = None, limit: int = BATCH) -> int:
    """Launch the queued executions; answers how many started."""
    started = 0
    next_queued = (
        select(ScheduleExecution)
        .where(ScheduleExecution.status == ExecutionStatus.QUEUED.value)
        .order_by(ScheduleExecution.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    for _ in range(limit):
        execution = await db.scalar(next_queued)
        if execution is None:
            await db.commit()
            break
        claimed_at = now or datetime.now(UTC)
        execution_id = execution.id
        execution.status = ExecutionStatus.RUNNING.value
        execution.started_at = claimed_at
        engine = (await db.connection()).engine
        await db.commit()
        # Pin one connection across the launcher's commits. A dead worker releases its
        # session lock on disconnect. Never return a possibly locked connection to the pool.
        async with engine.connect() as connection, AsyncSession(connection, expire_on_commit=False) as worker:
            try:
                await worker.execute(select(func.pg_advisory_lock(LAUNCH_LOCK, execution_id)))
                started += await _run_one(worker, execution_id, launch, claimed_at)
                await worker.execute(select(func.pg_advisory_unlock(LAUNCH_LOCK, execution_id)))
            except BaseException:
                await connection.invalidate()
                raise

    return started


async def settle(db: AsyncSession, *, now: datetime) -> int:
    """Close the executions whose conversation has ended; answers how many were closed."""
    # A scheduled run gets a fresh conversation. A removed instance means its original
    # sandbox ended, even if reconciliation already reset the conversation to idle.
    sandbox_removed = (
        select(SandboxInstance.id)
        .where(SandboxInstance.conversation_id == Conversation.id, SandboxInstance.state == InstanceState.REMOVED.value)
        .exists()
    )
    found = await db.execute(
        select(ScheduleExecution, Conversation.execution_status, Conversation.is_deleted, sandbox_removed)
        .join(Conversation, Conversation.id == ScheduleExecution.conversation_id)
        .where(ScheduleExecution.status == ExecutionStatus.RUNNING.value)
        .with_for_update(of=ScheduleExecution, skip_locked=True)
    )
    closed = 0
    for execution, status, deleted, removed in found.all():
        if deleted:
            execution.status = ExecutionStatus.CANCELLED.value
            execution.finished_at = now
        elif status == ConversationStatus.FINISHED.value:
            execution.status = ExecutionStatus.SUCCEEDED.value
            execution.finished_at = now
        elif status == ConversationStatus.ERROR.value:
            await _fail(db, execution, "The conversation ended in an error.", now)
        elif removed:
            await _fail(db, execution, "The conversation's sandbox ended before the run finished.", now)
        else:
            continue
        closed += 1
    await db.commit()

    return closed


async def give_up_on_lost_runs(db: AsyncSession, *, now: datetime, after: timedelta) -> int:
    """Fail the executions handed out long ago that never got a conversation: the process that took them died."""
    found = await db.execute(
        select(ScheduleExecution)
        .where(
            ScheduleExecution.status == ExecutionStatus.RUNNING.value,
            ScheduleExecution.conversation_id.is_(None),
            ScheduleExecution.started_at < now - after,
        )
        .with_for_update(skip_locked=True)
    )
    lost = 0
    for execution in found.scalars().all():
        if await db.scalar(select(func.pg_try_advisory_xact_lock(LAUNCH_LOCK, execution.id))):
            await _fail(db, execution, "The run was lost before its conversation was made.", now)
            lost += 1
    await db.commit()

    return lost
