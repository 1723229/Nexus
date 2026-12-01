from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.acp.providers import ProviderRegistry, default_registry
from ...infrastructure.config.settings import get_settings
from ..agent.models import AgentDefinition
from ..common.exceptions import PermissionDeniedError, ResourceExistsError, ResourceNotFoundError, ValidationError
from ..project.models import ProjectMember
from ..project.policy import can_manage_project
from ..project.service import ProjectService
from . import cron
from .errors import ScheduleChanged
from .execution import manual_tick
from .models import OVERLAP_ALLOW, OVERLAP_SKIP, ScheduleExecution, ScheduleJob
from .scheduler import skip_waiting
from .schemas import ScheduleCreate

CONFIG_FIELDS = ("name", "prompt", "timezone", "cron", "provider", "agent_id", "project_id")
"""What a run does or where it files its chat: an edit of any of them is a new revision."""


class ScheduleService:
    def __init__(self, projects: ProjectService | None = None, registry: ProviderRegistry | None = None) -> None:
        self.projects = projects or ProjectService()
        self.registry = registry or default_registry()

    @staticmethod
    def check_timing(expression: str, timezone: str) -> None:
        """Refuse an expression that cannot fire, fires more often than the deployment allows, or a timezone that is unknown."""
        try:
            cron.validate_timezone(timezone)
            cron.validate_cron(expression)
        except ValueError as error:
            raise ValidationError(str(error)) from error
        floor = get_settings().SCHEDULE_MIN_INTERVAL_SECONDS
        if floor > 0 and cron.min_interval_seconds(expression) < floor:
            raise ValidationError(f"The schedule may not fire more often than every {floor} seconds")

    async def _agent(self, raw: object, user_id: int, db: AsyncSession) -> AgentDefinition:
        text = str(raw).removeprefix("agent_")
        if not text.isdigit() or int(text) < 1:
            raise ValidationError("agent_id must be agent_<number>")
        agent = await db.scalar(
            select(AgentDefinition).where(AgentDefinition.id == int(text), AgentDefinition.created_by == user_id)
        )
        if agent is None:
            raise ResourceNotFoundError("Agent not found")
        return agent

    def _provider(self, provider: str) -> str:
        try:
            self.registry.get(provider)
        except KeyError as error:
            raise ValidationError("ACP provider is unavailable") from error
        return provider

    async def _manageable(self, job: ScheduleJob, user_id: int, db: AsyncSession, action: str) -> None:
        role = await self.projects.role_for_user(job.project_id, user_id, db)
        if not can_manage_project(role):
            raise PermissionDeniedError(f"Only project owners and editors may {action} schedules")

    async def create(
        self, values: ScheduleCreate, user_id: int, db: AsyncSession, *, client_request_id: str | None = None
    ) -> ScheduleJob:
        """Create a job.  A repeated ``client_request_id`` of the same account gives back the job it made the first time."""
        if client_request_id is not None:
            existing = await db.scalar(
                select(ScheduleJob).where(ScheduleJob.created_by == user_id, ScheduleJob.client_request_id == client_request_id)
            )
            if existing is not None:
                return existing
        self.check_timing(values.cron, values.timezone)
        role = await self.projects.role_for_user(values.project_id, user_id, db)
        if not can_manage_project(role):
            raise PermissionDeniedError("Only project owners and editors may create schedules")
        limit = get_settings().SCHEDULE_MAX_PER_USER
        if limit > 0 and await self.count_for_user(user_id, db) >= limit:
            raise ValidationError(f"An account may have at most {limit} schedules")
        agent_id: int | None = None
        provider = values.provider or get_settings().ACP_DEFAULT_PROVIDER
        if values.agent_id not in (None, ""):
            agent = await self._agent(values.agent_id, user_id, db)
            agent_id, provider = agent.id, agent.provider
        job = ScheduleJob(
            project_id=values.project_id,
            created_by=user_id,
            name=values.name,
            cron=values.cron,
            prompt=values.prompt,
            timezone=values.timezone,
            provider=self._provider(provider),
            agent_id=agent_id,
            provider_explicit=values.provider is not None or agent_id is not None,
            overlap_policy=values.overlap_policy,
            enabled=values.enabled,
            client_request_id=client_request_id,
        )
        db.add(job)
        try:
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            if client_request_id is not None:
                again = await db.scalar(
                    select(ScheduleJob).where(
                        ScheduleJob.created_by == user_id, ScheduleJob.client_request_id == client_request_id
                    )
                )
                if again is not None:
                    return again
            raise ResourceExistsError("The schedule could not be created") from error
        await db.refresh(job)
        return job

    async def get(self, job_id: int, user_id: int, db: AsyncSession) -> ScheduleJob:
        job = await db.get(ScheduleJob, job_id)
        if job is None:
            raise ResourceNotFoundError("Schedule not found")
        await self.projects.role_for_user(job.project_id, user_id, db)  # not a member: it is not there for this account
        return job

    async def list_for_user(self, user_id: int, db: AsyncSession) -> list[ScheduleJob]:
        result = await db.execute(
            select(ScheduleJob)
            .join(ProjectMember, ProjectMember.project_id == ScheduleJob.project_id)
            .where(ProjectMember.user_id == user_id)
            .order_by(ScheduleJob.id)
        )
        return list(result.scalars().all())

    async def count_for_user(self, user_id: int, db: AsyncSession) -> int:
        total = await db.scalar(select(func.count()).select_from(ScheduleJob).where(ScheduleJob.created_by == user_id))
        return int(total or 0)

    async def update(
        self,
        job_id: int,
        values: dict[str, Any],
        user_id: int,
        db: AsyncSession,
        *,
        expected_revision: int | None = None,
    ) -> ScheduleJob:
        job = await self.get(job_id, user_id, db)
        await self._manageable(job, user_id, db, "update")
        if expected_revision is not None and expected_revision != job.config_revision:
            raise ScheduleChanged("The schedule was changed since it was opened")
        changed = False
        if values.get("project_id") is not None:
            project_id = int(values["project_id"])
            if project_id != job.project_id:
                target = await self.projects.role_for_user(project_id, user_id, db)
                if not can_manage_project(target):
                    raise PermissionDeniedError("Only project owners and editors may update schedules")
                job.project_id, changed = project_id, True
        for field in ("name", "prompt", "timezone", "cron"):
            value = values.get(field)
            if isinstance(value, str) and value.strip() and value.strip() != getattr(job, field):
                setattr(job, field, value.strip())
                changed = True
        if isinstance(values.get("provider"), str) and values["provider"].strip():
            provider = self._provider(values["provider"].strip())
            if provider != job.provider or not job.provider_explicit:
                job.provider, job.provider_explicit, changed = provider, True, True
        if "agent_id" in values:
            raw = str(values["agent_id"] or "")
            if raw == "":
                changed = changed or job.agent_id is not None
                job.agent_id = None
            else:
                agent = await self._agent(raw, user_id, db)
                if agent.id != job.agent_id or agent.provider != job.provider:
                    job.agent_id, job.provider, job.provider_explicit, changed = agent.id, agent.provider, True, True
        timing_changed = any(field in values for field in ("cron", "timezone"))
        if timing_changed:
            self.check_timing(job.cron, job.timezone)
        now = datetime.now(UTC)
        if timing_changed and changed:
            job.last_triggered_at = now  # a new cadence starts from now, and does not fire for the time before the edit
        if isinstance(values.get("enabled"), bool) and values["enabled"] != job.enabled:
            if values["enabled"]:
                self.check_timing(job.cron, job.timezone)
                job.enabled = True
                job.disabled_reason = job.disabled_detail = job.disabled_at = None
                job.last_triggered_at = now  # turned back on: it does not make up the fires it was off for
            else:
                job.enabled = False
                await skip_waiting(db, job.id, reason="The schedule was turned off", now=now)
        policy = values.get("overlap_policy")
        if policy is not None:
            if policy not in (OVERLAP_SKIP, OVERLAP_ALLOW):
                raise ValidationError("overlap_policy must be skip or allow")
            job.overlap_policy = policy
        if changed:
            job.config_revision += 1
        await db.commit()
        await db.refresh(job)
        return job

    async def start_manual(self, job_id: int, user_id: int, db: AsyncSession) -> str:
        """Queue a run the owner asked for, and give its tick.  It runs whatever the job's state and overlap policy are."""
        job = await self.get(job_id, user_id, db)
        await self._manageable(job, user_id, db, "run")
        tick = manual_tick()
        run = ScheduleExecution(job_id=job.id, tick=tick, status="queued")
        run.created_at = datetime.now(UTC)
        db.add(run)
        await db.commit()
        return tick

    async def delete(self, job_id: int, user_id: int, db: AsyncSession) -> None:
        job = await self.get(job_id, user_id, db)
        await self._manageable(job, user_id, db, "delete")
        await db.delete(job)
        await db.commit()
