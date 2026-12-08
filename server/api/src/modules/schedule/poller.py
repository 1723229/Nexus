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

from sqlalchemy import SQLColumnExpression, and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..conversation.models import Conversation
from ..conversation.models import ExecutionStatus as ConversationStatus
from ..project.models import Project, ProjectMemberRole
from ..project.policy import RANK, role_of
from ..sandbox.models import InstanceState, SandboxInstance
from ..user.models import User
from .cron import InvalidScheduleError, ScheduleExhausted, due_tick, next_tick, tick_name
from .models import MANUAL_TICK_PREFIX, ExecutionStatus, OverlapPolicy, ScheduleDisableEvent, ScheduleExecution, ScheduleJob

logger = logging.getLogger(__name__)

BATCH = 50
"""Rows locked in one transaction, in deadline order."""

FAILURES_TO_DISABLE = 3
"""Consecutive failed runs after which a job is switched off."""

ERROR_MAX = 2000
LAUNCH_LOCK = 7_265_004
"""Two-key advisory locks are scoped to this namespace and a schedule execution id."""

REASON_INVALID = "invalid_schedule"
REASON_EXHAUSTED = "schedule_exhausted"
REASON_FAILING = "consecutive_failures"
REASON_OWNER_LEFT = "owner_left_project"
REASON_READ_ONLY = "project_read_only"
REASON_OWNER_INACTIVE = "owner_inactive"
INACTIVE_DETAIL = "The owner's account is inactive."
DISABLED_DETAIL = "The schedule was disabled before dispatch."
TERMINAL = (ConversationStatus.FINISHED.value, ConversationStatus.ERROR.value, ConversationStatus.STUCK.value)


class TransientLaunchError(Exception):
    """The run could not start for a reason that will pass (no free sandbox); it is skipped, not counted as a failure."""


class DispatchUnconfirmedError(Exception):
    """The engine may have received the prompt. Keep the durable intent for recovery."""


class LaunchCancelledError(Exception):
    """The job was deleted or its automatic execution was disabled."""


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


Launcher = Callable[[AsyncSession, ScheduleJob, ScheduleExecution], Awaitable[str]]
"""Starts or recovers one run and returns its conversation id."""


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
    job.next_run_at = None
    event = ScheduleDisableEvent(job_id=job.id, reason=reason, source=source, execution_id=execution_id, detail=detail)
    event.created_at = now
    db.add(event)
    await db.flush()
    if reason == REASON_EXHAUSTED:
        # No more deadlines does not revoke a previously queued occurrence.
        return
    await db.execute(
        update(ScheduleExecution)
        .where(
            ScheduleExecution.job_id == job.id,
            ScheduleExecution.status == ExecutionStatus.QUEUED.value,
            ~ScheduleExecution.tick.startswith(MANUAL_TICK_PREFIX),
        )
        .values(status=ExecutionStatus.CANCELLED.value, finished_at=now, error=DISABLED_DETAIL)
    )


def _sandbox_removed() -> SQLColumnExpression[bool]:
    return (
        select(SandboxInstance.id)
        .where(SandboxInstance.conversation_id == Conversation.id, SandboxInstance.state == InstanceState.REMOVED.value)
        .correlate(Conversation)
        .exists()
    )


async def _overlapping(db: AsyncSession, job: ScheduleJob) -> bool:
    pending = (
        select(ScheduleExecution.id)
        .outerjoin(Conversation, Conversation.id == ScheduleExecution.conversation_id)
        .where(
            ScheduleExecution.job_id == job.id,
            or_(
                ScheduleExecution.status == ExecutionStatus.QUEUED.value,
                and_(
                    ScheduleExecution.status == ExecutionStatus.RUNNING.value,
                    or_(
                        ScheduleExecution.conversation_id.is_(None),
                        and_(
                            Conversation.is_deleted.is_(False),
                            Conversation.execution_status.not_in(TERMINAL),
                            ~_sandbox_removed(),
                        ),
                    ),
                ),
            ),
        )
        .exists()
    )

    return bool(await db.scalar(select(pending)))


async def _record_tick(db: AsyncSession, job: ScheduleJob, tick: datetime, now: datetime, report: Polled) -> None:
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
    if made.scalar_one_or_none() is not None:
        if skip:
            report.skipped += 1
        else:
            report.queued.append(job.id)


async def poll(db: AsyncSession, *, now: datetime) -> Polled:
    """Create the executions the due jobs owe; nothing is launched here."""
    report = Polled()
    query = (
        select(ScheduleJob, User.is_deleted)
        .join(User, User.id == ScheduleJob.owner_id)
        .where(
            ScheduleJob.enabled.is_(True),
            ScheduleJob.is_deleted.is_(False),
            ScheduleJob.trigger_type == "cron",
            or_(ScheduleJob.next_run_at <= now, ScheduleJob.next_run_at.is_(None)),
        )
        .order_by(ScheduleJob.next_run_at.asc().nulls_last(), ScheduleJob.id)
        .limit(BATCH)
        .with_for_update(of=ScheduleJob, skip_locked=True)
        .execution_options(populate_existing=True)
    )
    while True:
        rows = (await db.execute(query)).all()
        for job, owner_inactive in rows:
            report.looked_at += 1
            job.last_polled_at = now
            try:
                if owner_inactive:
                    raise LaunchAccessError(REASON_OWNER_INACTIVE, INACTIVE_DETAIL)
                # The stored deadline selects due rows. A fixed clock for all
                # batches keeps normal ticks intact and coalesces missed ticks.
                tick = due_tick(job.cron, job.timezone, now, last_triggered=job.last_triggered_at, created=job.created_at)
                try:
                    following = next_tick(job.cron, job.timezone, now)
                except ScheduleExhausted:
                    following = None
                if tick is not None:
                    await _require_project_write(db, job, lock=False)
                    await _record_tick(db, job, tick, now, report)
                job.next_run_at = following
                if following is None:
                    await disable(db, job, REASON_EXHAUSTED, "The schedule has ended.", source="system", now=now)
                    report.disabled.append(job.id)
            except InvalidScheduleError as error:
                await disable(db, job, REASON_INVALID, str(error), source="system", now=now)
                report.disabled.append(job.id)
            except LaunchAccessError as error:
                await disable(db, job, error.reason, str(error), source="system", now=now)
                report.disabled.append(job.id)
        await db.commit()
        if len(rows) < BATCH:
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
    execution.dispatch_prompt = None
    await db.flush()
    job = await db.get(ScheduleJob, execution.job_id, with_for_update=True, populate_existing=True)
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


async def launch_allowed(db: AsyncSession, job: ScheduleJob, execution: ScheduleExecution) -> bool:
    if job.is_deleted:
        return False
    if execution.tick.startswith(MANUAL_TICK_PREFIX):
        return True
    if not job.enabled and job.disabled_reason != REASON_EXHAUSTED:
        return False
    paused = (
        select(ScheduleDisableEvent.id)
        .where(
            ScheduleDisableEvent.job_id == job.id,
            ScheduleDisableEvent.created_at >= execution.created_at,
            ScheduleDisableEvent.reason != REASON_EXHAUSTED,
        )
        .exists()
    )
    return not bool(await db.scalar(select(paused)))


def _cancel(execution: ScheduleExecution, now: datetime, detail: str) -> None:
    execution.status = ExecutionStatus.CANCELLED.value
    execution.finished_at = now
    execution.error = detail
    execution.dispatch_prompt = None


async def _run_one(db: AsyncSession, execution_id: int, launch: Launcher, now: datetime) -> int:
    """Launch one handed-out execution; answers 1 when its conversation started."""
    execution = await db.scalar(
        select(ScheduleExecution)
        .where(
            ScheduleExecution.id == execution_id,
            ScheduleExecution.status == ExecutionStatus.RUNNING.value,
            or_(ScheduleExecution.conversation_id.is_(None), ScheduleExecution.dispatch_prompt.is_not(None)),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if execution is None:
        await db.commit()
        return 0

    job = await db.get(ScheduleJob, execution.job_id, populate_existing=True)
    if job is None or (execution.conversation_id is None and not await launch_allowed(db, job, execution)):
        _cancel(execution, now, DISABLED_DETAIL)
        await db.commit()
        return 0

    try:
        if execution.conversation_id is None:
            await require_launch_access(db, job, lock_project=False)
        conversation_id = await launch(db, job, execution)
    except Exception as error:
        await db.rollback()
        await db.refresh(execution)
        if isinstance(error, LaunchAccessError):
            _cancel(execution, now, str(error))
            current = await db.get(ScheduleJob, execution.job_id, with_for_update=True, populate_existing=True)
            if current is not None and current.enabled:
                await disable(db, current, error.reason, str(error), source="system", now=now)
        elif isinstance(error, LaunchCancelledError):
            _cancel(execution, now, str(error))
        elif isinstance(error, DispatchUnconfirmedError):
            # Keep the original start time and message for a safe retry on another tick.
            execution.error = str(error)[:ERROR_MAX]
        elif isinstance(error, TransientLaunchError):
            execution.status = ExecutionStatus.SKIPPED.value
            execution.error = str(error)[:ERROR_MAX]
            execution.finished_at = now
        else:
            logger.warning("scheduled run of job %s failed to start: %s", execution.job_id, type(error).__name__)
            await _fail(db, execution, str(error) or type(error).__name__, now)
        await db.commit()
        return 0

    execution.conversation_id = conversation_id
    execution.dispatch_prompt = None
    execution.error = None
    await db.commit()

    return 1


async def start_queued(
    db: AsyncSession,
    *,
    launch: Launcher,
    now: datetime | None = None,
    limit: int = BATCH,
) -> int:
    """Recover prepared messages and launch queued executions, with one claim per execution."""
    started = 0
    recovering = await db.scalars(
        select(ScheduleExecution.id)
        .where(
            ScheduleExecution.status == ExecutionStatus.RUNNING.value,
            ScheduleExecution.dispatch_prompt.is_not(None),
        )
        .order_by(ScheduleExecution.id)
        .limit(limit)
    )
    pending = recovering.all()
    engine = (await db.connection()).engine
    await db.commit()
    # A session-level lock spans the commits in provisioning and dispatch. Another worker
    # may see a prepared execution while this one is sending it, so recovery never waits.
    for execution_id in pending:
        async with engine.connect() as connection, AsyncSession(connection, expire_on_commit=False) as worker:
            try:
                locked = await worker.scalar(select(func.pg_try_advisory_lock(LAUNCH_LOCK, execution_id)))
                if locked:
                    started += await _run_one(worker, execution_id, launch, now or datetime.now(UTC))
                    await worker.execute(select(func.pg_advisory_unlock(LAUNCH_LOCK, execution_id)))
            except BaseException:
                await connection.invalidate()
                raise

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
    found = await db.execute(
        select(ScheduleExecution, Conversation.execution_status, Conversation.is_deleted, _sandbox_removed())
        .join(Conversation, Conversation.id == ScheduleExecution.conversation_id)
        .where(
            ScheduleExecution.status == ExecutionStatus.RUNNING.value,
            ScheduleExecution.dispatch_prompt.is_(None),
            or_(Conversation.is_deleted.is_(True), Conversation.execution_status.in_(TERMINAL), _sandbox_removed()),
        )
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
        elif status == ConversationStatus.STUCK.value:
            await _fail(db, execution, "The conversation got stuck and could not continue.", now)
        elif removed:
            await _fail(db, execution, "The conversation's sandbox ended before the run finished.", now)
        else:
            continue
        closed += 1
    await db.commit()

    return closed


async def give_up_on_lost_runs(db: AsyncSession, *, now: datetime, after: timedelta, include_dispatches: bool = True) -> int:
    """Close expired claims whose worker no longer owns them."""
    pending: SQLColumnExpression[bool] = ScheduleExecution.conversation_id.is_(None)
    if include_dispatches:
        pending = or_(pending, ScheduleExecution.dispatch_prompt.is_not(None))
    found = await db.execute(
        select(ScheduleExecution)
        .where(ScheduleExecution.status == ExecutionStatus.RUNNING.value, pending, ScheduleExecution.started_at < now - after)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    lost = 0
    for execution in found.scalars().all():
        if await db.scalar(select(func.pg_try_advisory_xact_lock(LAUNCH_LOCK, execution.id))):
            detail = (
                "The sandbox did not confirm the scheduled message before the recovery deadline."
                if execution.dispatch_prompt is not None
                else "The run was lost before its conversation was made."
            )
            await _fail(db, execution, detail, now)
            lost += 1
    await db.commit()

    return lost
