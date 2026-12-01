from math import ceil

from fastapi import APIRouter, Body
from sqlalchemy import select

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.config.settings import get_settings
from ...infrastructure.database.session import get_session_factory
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.exceptions import ValidationError
from ..common.pagination import IntIdDep
from . import execution
from .dependencies import ScheduleServiceDep
from .errors import RunNotStarted
from .models import ScheduleExecution, ScheduleJob
from .presentation import native_schedule, summaries
from .schemas import ScheduleCreate

router = APIRouter(tags=["Schedules"])


def _cron_from_cadence(cadence: object) -> str:
    if not isinstance(cadence, dict):
        raise ValidationError("cadence is required")
    frequency = cadence.get("frequency")
    if frequency == "cron":
        expression = cadence.get("expression")
        if isinstance(expression, str) and expression.strip():
            return expression.strip()
        raise ValidationError("cadence expression is required")
    try:
        hour = int(cadence.get("hour", 0))
        minute = int(cadence.get("minute", 0))
    except (TypeError, ValueError) as error:
        raise ValidationError("cadence time is invalid") from error
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValidationError("cadence time is invalid")
    if frequency == "hourly":
        return f"{minute} * * * *"
    if frequency == "daily":
        return f"{minute} {hour} * * *"
    if frequency == "weekdays":
        return f"{minute} {hour} * * 1-5"
    if frequency == "weekly":
        days = cadence.get("daysOfWeek") or [1]
        if not isinstance(days, list) or not days:
            raise ValidationError("weekly cadence requires a day")
        try:
            numbers = sorted({int(day) for day in days})
        except (TypeError, ValueError) as error:
            raise ValidationError("weekly cadence days are invalid") from error
        if any(day < 0 or day > 6 for day in numbers):
            raise ValidationError("weekly cadence days are invalid")
        return f"{minute} {hour} * * {','.join(str(day) for day in numbers)}"
    raise ValidationError("cadence is invalid")


def _refuse_files(body: dict[str, object]) -> None:
    if body.get("file_ids"):
        raise ValidationError("Schedules cannot carry files")


async def _shown(job: ScheduleJob, db: AsyncSessionDep) -> dict[str, object]:
    return native_schedule(job, (await summaries(db, [job.id]))[job.id])


@router.get("")
async def list_schedules(principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ScheduleServiceDep) -> dict[str, object]:
    settings = get_settings()
    jobs = await service.list_for_user(principal.user_id, db)
    counted = await summaries(db, [job.id for job in jobs])
    return {
        "schedules": [native_schedule(job, counted[job.id]) for job in jobs],
        "limits": {
            "maxPerUser": settings.SCHEDULE_MAX_PER_USER,
            "minIntervalMinutes": max(1, ceil(settings.SCHEDULE_MIN_INTERVAL_SECONDS / 60)),
            "requireProject": True,
        },
    }


@router.post("", status_code=201)
async def create_schedule(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: ScheduleServiceDep,
    body: dict[str, object] = Body(default_factory=dict),
) -> dict[str, object]:
    _refuse_files(body)
    request_id = body.get("clientRequestId")
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValidationError("clientRequestId is required")
    project_id = body.get("chatProjectId") or body.get("projectId")
    if project_id is None:
        projects = await service.projects.list_for_user(principal.user_id, db)
        if not projects:
            raise ValidationError("project is required")
        project_id = projects[0].id
    name, prompt, agent_id = body.get("name"), body.get("prompt"), body.get("agent_id")
    if not isinstance(name, str) or not name.strip() or not isinstance(prompt, str) or not prompt.strip():
        raise ValidationError("name and prompt are required")
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValidationError("agent_id is required")
    values = ScheduleCreate(
        project_id=int(str(project_id)),
        name=name.strip(),
        cron=_cron_from_cadence(body.get("cadence")),
        prompt=prompt.strip(),
        timezone=str(body.get("timezone") or "UTC"),
        provider=str(body["provider"]) if isinstance(body.get("provider"), str) else None,
        agent_id=agent_id,
        overlap_policy=str(body.get("overlapPolicy") or "skip"),
        enabled=body.get("enabled") is not False,
    )
    job = await service.create(values, principal.user_id, db, client_request_id=request_id.strip())
    return await _shown(job, db)


@router.get("/{job_id}")
async def get_schedule(
    job_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ScheduleServiceDep
) -> dict[str, object]:
    return await _shown(await service.get(job_id, principal.user_id, db), db)


@router.patch("/{job_id}")
async def update_schedule(
    job_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: ScheduleServiceDep,
    body: dict[str, object] = Body(default_factory=dict),
) -> dict[str, object]:
    _refuse_files(body)
    updates: dict[str, object] = {
        target: body[source]
        for source, target in (
            ("name", "name"),
            ("prompt", "prompt"),
            ("timezone", "timezone"),
            ("enabled", "enabled"),
            ("provider", "provider"),
            ("agent_id", "agent_id"),
            ("overlapPolicy", "overlap_policy"),
        )
        if source in body
    }
    if "cadence" in body:
        updates["cron"] = _cron_from_cadence(body["cadence"])
    if body.get("chatProjectId") is not None:
        updates["project_id"] = int(str(body["chatProjectId"]))
    expected = body.get("expectedConfigRevision")
    if expected is not None and (not isinstance(expected, int) or isinstance(expected, bool)):
        raise ValidationError("expectedConfigRevision must be a number")
    job = await service.update(job_id, updates, principal.user_id, db, expected_revision=expected)
    return await _shown(job, db)


@router.delete("/{job_id}")
async def delete_schedule(
    job_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ScheduleServiceDep
) -> dict[str, str]:
    await service.delete(job_id, principal.user_id, db)
    return {"id": str(job_id)}


@router.post("/{job_id}/run", status_code=201)
async def run_schedule(
    job_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ScheduleServiceDep
) -> dict[str, str]:
    """Run the schedule now, in this request: it answers when the chat exists, with the id the client opens it by."""
    tick = await service.start_manual(job_id, principal.user_id, db)
    factory = get_session_factory()
    turn_id = await execution.execute(factory, job_id, tick)
    if turn_id is not None:
        conversation_id = await execution.conversation_of(factory, turn_id)
        if conversation_id is not None:
            return {"scheduleId": str(job_id), "conversationId": str(conversation_id), "status": "started"}
    async with factory() as fresh:
        ended = await fresh.scalar(
            select(ScheduleExecution).where(ScheduleExecution.job_id == job_id, ScheduleExecution.tick == tick)
        )
    reason = ended.error_message if ended is not None and ended.error_message else "The run could not be started"
    raise RunNotStarted(reason)
