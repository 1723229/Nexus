from fastapi import APIRouter

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import IntIdDep, ItemsPerPageDep, PageDep
from .dependencies import ProjectServiceDep
from .schemas import ProjectCreate, ProjectMemberCreate, ProjectMemberRead, ProjectMemberUpdate, ProjectRead, ProjectUpdate

router = APIRouter(tags=["Projects"])


@router.get("/", response_model=list[ProjectRead])
async def list_projects(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: ProjectServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 100,
) -> list[ProjectRead]:
    return [
        ProjectRead.model_validate(project, from_attributes=True)
        for project in await service.list_for_user(principal.user_id, db)
    ]


@router.post("/", response_model=ProjectRead, status_code=201)
async def create_project(
    values: ProjectCreate, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ProjectServiceDep
) -> ProjectRead:
    return ProjectRead.model_validate(await service.create(values, principal.user_id, db), from_attributes=True)


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(
    project_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ProjectServiceDep
) -> ProjectRead:
    return ProjectRead.model_validate(
        await service.get_for_user(project_id, principal.user_id, db), from_attributes=True
    )


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: IntIdDep,
    values: ProjectUpdate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: ProjectServiceDep,
) -> ProjectRead:
    return ProjectRead.model_validate(
        await service.update_for_user(project_id, values, principal.user_id, db), from_attributes=True
    )


@router.delete("/{project_id}", status_code=204)
async def delete_project(
    project_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ProjectServiceDep
) -> None:
    await service.delete_for_user(project_id, principal.user_id, db)


@router.get("/{project_id}/members", response_model=list[ProjectMemberRead])
async def list_project_members(
    project_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ProjectServiceDep
) -> list[ProjectMemberRead]:
    return [
        ProjectMemberRead.model_validate(member, from_attributes=True)
        for member in await service.members(project_id, principal.user_id, db)
    ]


@router.post("/{project_id}/members", response_model=ProjectMemberRead, status_code=201)
async def add_project_member(
    project_id: IntIdDep,
    values: ProjectMemberCreate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: ProjectServiceDep,
) -> ProjectMemberRead:
    return ProjectMemberRead.model_validate(
        await service.add_member(project_id, values, principal.user_id, db), from_attributes=True
    )


@router.delete("/{project_id}/members/{user_id}", status_code=204)
async def remove_project_member(
    project_id: IntIdDep, user_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ProjectServiceDep
) -> None:
    await service.remove_member(project_id, user_id, principal.user_id, db)


@router.patch("/{project_id}/members/{user_id}", response_model=ProjectMemberRead)
async def update_project_member(
    project_id: IntIdDep,
    user_id: IntIdDep,
    values: ProjectMemberUpdate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: ProjectServiceDep,
) -> ProjectMemberRead:
    return ProjectMemberRead.model_validate(
        await service.update_member(project_id, user_id, values, principal.user_id, db), from_attributes=True
    )
