"""Scheduled tasks: a caller's own cron jobs, and the runs of each.

A task belongs to its creator, who is the only one who sees it. It runs as them, with their credentials and
settings at the time it fires, so nothing about the run is stored with the task but the prompt.
"""

import secrets
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..project.models import ProjectMemberRole
from ..project.policy import RANK, role_of
from ..user.models import User
from .cron import InvalidScheduleError, check_cron, check_timezone, next_tick
from .exceptions import (
    ScheduleInvalidError,
    ScheduleJobNotFoundError,
    ScheduleLimitReachedError,
    ScheduleNameTakenError,
    ScheduleProjectAccessError,
)
from .models import MANUAL_TICK_PREFIX, ExecutionStatus, ScheduleExecution, ScheduleJob
from .poller import disable
from .schemas import ScheduleCreate, ScheduleExecutionRead, ScheduleRead, ScheduleUpdate

MAX_JOBS_PER_USER = 50
PAGE = 100

REASON_BY_USER = "disabled_by_owner"


def _checked(cron: str, timezone: str, now: datetime) -> datetime:
    try:
        check_cron(cron)
        check_timezone(timezone)
        return next_tick(cron, timezone, now)
    except InvalidScheduleError as error:
        raise ScheduleInvalidError() from error


def _read(job: ScheduleJob, last: ScheduleExecution | None, now: datetime) -> ScheduleRead:
    upcoming = None
    if job.enabled:
        try:
            upcoming = job.next_run_at or next_tick(job.cron, job.timezone, now)
        except InvalidScheduleError:
            upcoming = None

    return ScheduleRead(
        id=job.id,
        name=job.name,
        cron=job.cron,
        timezone=job.timezone,
        prompt=job.prompt,
        project_id=job.project_id,
        overlap_policy=job.overlap_policy,
        enabled=job.enabled,
        next_run_at=upcoming,
        last_triggered_at=job.last_triggered_at,
        disabled_reason=job.disabled_reason,
        disabled_detail=job.disabled_detail,
        disabled_at=job.disabled_at,
        created_at=job.created_at,
        last_run=None if last is None else ScheduleExecutionRead.model_validate(last, from_attributes=True),
    )


async def _last_runs(db: AsyncSession, job_ids: list[int]) -> dict[int, ScheduleExecution]:
    if not job_ids:
        return {}
    newest = (
        select(func.max(ScheduleExecution.id)).where(ScheduleExecution.job_id.in_(job_ids)).group_by(ScheduleExecution.job_id)
    )
    found = await db.execute(select(ScheduleExecution).where(ScheduleExecution.id.in_(newest)))

    return {run.job_id: run for run in found.scalars().all()}


class ScheduleService:
    """Everything the routes do with a caller's own tasks."""

    async def _mine(self, db: AsyncSession, job_id: int, user_id: int, *, lock: bool = False) -> ScheduleJob:
        query = select(ScheduleJob).where(
            ScheduleJob.id == job_id, ScheduleJob.owner_id == user_id, ScheduleJob.is_deleted.is_(False)
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        job = await db.scalar(query)
        if job is None:
            raise ScheduleJobNotFoundError()

        return job

    async def _commit(self, db: AsyncSession) -> None:
        try:
            await db.commit()
        except IntegrityError as clash:
            await db.rollback()
            raise ScheduleNameTakenError() from clash

    async def list_mine(self, user_id: int, db: AsyncSession, *, now: datetime | None = None) -> list[ScheduleRead]:
        moment = now or datetime.now(UTC)
        found = await db.execute(
            select(ScheduleJob)
            .where(ScheduleJob.owner_id == user_id, ScheduleJob.is_deleted.is_(False))
            .order_by(ScheduleJob.id.desc())
        )
        jobs = list(found.scalars().all())
        last = await _last_runs(db, [job.id for job in jobs])

        return [_read(job, last.get(job.id), moment) for job in jobs]

    async def get(self, job_id: int, user_id: int, db: AsyncSession, *, now: datetime | None = None) -> ScheduleRead:
        job = await self._mine(db, job_id, user_id)
        last = await _last_runs(db, [job.id])

        return _read(job, last.get(job.id), now or datetime.now(UTC))

    async def create(
        self, payload: ScheduleCreate, user_id: int, db: AsyncSession, *, now: datetime | None = None
    ) -> ScheduleRead:
        moment = now or datetime.now(UTC)
        upcoming = _checked(payload.cron, payload.timezone, moment)
        # Serialize creates for this owner through the count and insert.
        await db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
        held = await db.scalar(
            select(func.count())
            .select_from(ScheduleJob)
            .where(ScheduleJob.owner_id == user_id, ScheduleJob.is_deleted.is_(False))
        )
        if (held or 0) >= MAX_JOBS_PER_USER:
            raise ScheduleLimitReachedError()
        if payload.project_id is not None:
            held_role = await role_of(db, payload.project_id, user_id)
            if held_role is None or RANK[held_role] < RANK[ProjectMemberRole.MEMBER.value]:
                raise ScheduleProjectAccessError()

        job = ScheduleJob(
            owner_id=user_id,
            name=payload.name,
            cron=payload.cron,
            prompt=payload.prompt,
            project_id=payload.project_id,
            timezone=payload.timezone,
            overlap_policy=payload.overlap_policy,
            enabled=payload.enabled,
            next_run_at=upcoming if payload.enabled else None,
        )
        job.created_at = moment
        db.add(job)
        await self._commit(db)
        await db.refresh(job)

        return _read(job, None, moment)

    async def change(
        self, job_id: int, payload: ScheduleUpdate, user_id: int, db: AsyncSession, *, now: datetime | None = None
    ) -> ScheduleRead:
        job = await self._mine(db, job_id, user_id, lock=True)
        moment = now or datetime.now(UTC)
        sent = payload.model_fields_set
        cron = payload.cron if payload.cron is not None else job.cron
        zone = payload.timezone if payload.timezone is not None else job.timezone
        cadence_changed = (cron, zone) != (job.cron, job.timezone)
        enabling = payload.enabled is True and not job.enabled
        if cadence_changed or enabling:
            upcoming = _checked(cron, zone, moment)
            if payload.enabled is not False and (job.enabled or enabling):
                job.next_run_at = upcoming
                job.last_triggered_at = moment

        for field in ("name", "cron", "prompt", "timezone", "overlap_policy"):
            if field in sent:
                setattr(job, field, getattr(payload, field))

        if payload.enabled is False and job.enabled:
            await disable(db, job, REASON_BY_USER, None, source="user", now=moment)
        elif enabling:
            job.enabled = True
            job.disabled_reason = None
            job.disabled_detail = None
            job.disabled_at = None
        job.updated_at = moment

        await self._commit(db)
        await db.refresh(job)
        last = await _last_runs(db, [job.id])

        return _read(job, last.get(job.id), moment)

    async def remove(self, job_id: int, user_id: int, db: AsyncSession) -> None:
        job = await self._mine(db, job_id, user_id, lock=True)
        job.is_deleted = True
        job.deleted_at = datetime.now(UTC)
        job.enabled = False
        job.next_run_at = None
        await db.commit()

    async def run_now(self, job_id: int, user_id: int, db: AsyncSession) -> ScheduleExecutionRead:
        """Queue one run at once, outside the schedule; the worker starts it on its next pass."""
        job = await self._mine(db, job_id, user_id)
        execution = ScheduleExecution(
            job_id=job.id, tick=f"{MANUAL_TICK_PREFIX}{secrets.token_hex(8)}", status=ExecutionStatus.QUEUED.value
        )
        db.add(execution)
        await db.commit()
        await db.refresh(execution)

        return ScheduleExecutionRead.model_validate(execution, from_attributes=True)

    async def executions(
        self, job_id: int, user_id: int, db: AsyncSession, *, limit: int = PAGE
    ) -> list[ScheduleExecutionRead]:
        job = await self._mine(db, job_id, user_id)
        found = await db.execute(
            select(ScheduleExecution)
            .where(ScheduleExecution.job_id == job.id)
            .order_by(ScheduleExecution.id.desc())
            .limit(min(limit, PAGE))
        )

        return [ScheduleExecutionRead.model_validate(run, from_attributes=True) for run in found.scalars().all()]
