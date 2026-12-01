from fastapi import APIRouter

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import IntIdDep, ItemsPerPageDep, PageDep
from .dependencies import TeamServiceDep
from .schemas import TeamCreate, TeamMemberCreate, TeamMemberRead, TeamMemberUpdate, TeamRead

router = APIRouter(tags=["Teams"])


@router.get("/", response_model=list[TeamRead])
async def list_teams(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: TeamServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 100,
) -> list[TeamRead]:
    return [TeamRead.model_validate(team, from_attributes=True) for team in await service.list_for_user(principal.user_id, db)]


@router.post("/", response_model=TeamRead, status_code=201)
async def create_team(
    values: TeamCreate, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: TeamServiceDep
) -> TeamRead:
    return TeamRead.model_validate(await service.create(values, principal.user_id, db), from_attributes=True)


@router.get("/{team_id}", response_model=TeamRead)
async def get_team(team_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: TeamServiceDep) -> TeamRead:
    return TeamRead.model_validate(await service.get_for_user(team_id, principal.user_id, db), from_attributes=True)


@router.get("/{team_id}/members", response_model=list[TeamMemberRead])
async def list_members(
    team_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: TeamServiceDep
) -> list[TeamMemberRead]:
    members = await service.members(team_id, principal.user_id, db)
    return [TeamMemberRead.model_validate(member, from_attributes=True) for member in members]


@router.post("/{team_id}/members", response_model=TeamMemberRead, status_code=201)
async def add_member(
    team_id: IntIdDep,
    values: TeamMemberCreate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: TeamServiceDep,
) -> TeamMemberRead:
    return TeamMemberRead.model_validate(
        await service.add_member(team_id, values, principal.user_id, db), from_attributes=True
    )


@router.delete("/{team_id}/members/{user_id}", status_code=204)
async def remove_member(
    team_id: IntIdDep, user_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: TeamServiceDep
) -> None:
    await service.remove_member(team_id, user_id, principal.user_id, db)


@router.patch("/{team_id}/members/{user_id}", response_model=TeamMemberRead)
async def update_member(
    team_id: IntIdDep,
    user_id: IntIdDep,
    values: TeamMemberUpdate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: TeamServiceDep,
) -> TeamMemberRead:
    return TeamMemberRead.model_validate(
        await service.update_member(team_id, user_id, values, principal.user_id, db), from_attributes=True
    )
