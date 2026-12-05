"""A caller's own scheduled tasks. Every route needs a login; nobody sees another account's tasks."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response, status

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.exceptions import PermissionDeniedError
from ..common.pagination import MAX_INTEGER_ID
from ..gateway.throttle import costly
from .agent_tools import router as agent_tools_router
from .schemas import ScheduleCreate, ScheduleExecutionRead, ScheduleRead, ScheduleUpdate
from .service import ScheduleService

JobIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="Scheduled task ID")]

router = APIRouter(prefix="/api/schedules", tags=["Schedules"])
router.include_router(agent_tools_router)
service = ScheduleService()


class ScopedCredentialCannotScheduleError(PermissionDeniedError):
    """A task starts conversations that run commands, so a credential limited to a few scopes does not write them."""

    public_detail = "A credential with a limited scope cannot change scheduled tasks."


def _writer(principal: CurrentPrincipalDep) -> None:
    if carries_a_scope(principal):
        raise ScopedCredentialCannotScheduleError()


@router.get("", response_model=list[ScheduleRead], summary="List your scheduled tasks")
async def list_schedules(db: AsyncSessionDep, principal: CurrentPrincipalDep) -> list[ScheduleRead]:
    return await service.list_mine(principal.user_id, db)


@router.post("", response_model=ScheduleRead, status_code=status.HTTP_201_CREATED, summary="Schedule a task")
async def create_schedule(payload: ScheduleCreate, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> ScheduleRead:
    _writer(principal)

    return await service.create(payload, principal.user_id, db)


@router.get("/{job_id}", response_model=ScheduleRead, summary="Read a scheduled task")
async def get_schedule(job_id: JobIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> ScheduleRead:
    return await service.get(job_id, principal.user_id, db)


@router.patch("/{job_id}", response_model=ScheduleRead, summary="Change or switch a scheduled task on or off")
async def update_schedule(
    job_id: JobIdDep, payload: ScheduleUpdate, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> ScheduleRead:
    _writer(principal)

    return await service.change(job_id, payload, principal.user_id, db)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a scheduled task")
async def delete_schedule(job_id: JobIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> Response:
    _writer(principal)
    await service.remove(job_id, principal.user_id, db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{job_id}/run",
    response_model=ScheduleExecutionRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run a task now",
    dependencies=[Depends(costly)],
)
async def run_schedule(job_id: JobIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> ScheduleExecutionRead:
    _writer(principal)

    return await service.run_now(job_id, principal.user_id, db)


@router.get("/{job_id}/executions", response_model=list[ScheduleExecutionRead], summary="The runs of a task, newest first")
async def list_executions(job_id: JobIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> list[ScheduleExecutionRead]:
    return await service.executions(job_id, principal.user_id, db)
