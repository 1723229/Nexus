"""Projects, their members and their join requests.

A project is reachable by its members, and by everyone when it is ``listed``; a private
one answers 404 to anyone else, so a name does not reveal that somebody else's project is
there. What a member may do is decided by their role: a maintainer manages the project and
its members, a member works in it, a viewer only reads.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Response, status
from fastcrud import PaginatedListResponse, compute_offset, paginated_response

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.config.settings import settings
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import MAX_INTEGER_ID, ItemsPerPageDep, PageDep
from .dependencies import ProjectServiceDep
from .memory import project_memory_dir, visible_file, visible_files
from .schemas import (
    JoinRequestCreate,
    JoinRequestDecision,
    JoinRequestRead,
    MemoryFileContent,
    MemoryFileRead,
    ProjectCreate,
    ProjectMemberAdd,
    ProjectMemberRead,
    ProjectMemberUpdate,
    ProjectRead,
    ProjectUpdate,
)

ProjectIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="Project ID")]
UserIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="User ID")]
JoinRequestIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="Join request ID")]

router = APIRouter(tags=["Projects"])


@router.get(
    "",
    response_model=PaginatedListResponse[ProjectRead],
    summary="List the projects you can see",
    responses={401: {"description": "Not authenticated"}},
)
async def list_projects(
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 10,
) -> dict:
    """Every listed project, plus the private ones the caller is a member of."""
    found, total = await projects.list_visible(
        principal.user_id, db, offset=compute_offset(page, items_per_page), limit=items_per_page
    )

    return paginated_response(crud_data={"data": found, "total_count": total}, page=page, items_per_page=items_per_page)


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project",
    responses={
        401: {"description": "Not authenticated"},
        409: {"description": "Another project holds that name"},
    },
)
async def create_project(
    payload: ProjectCreate,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> ProjectRead:
    """Create a project; its creator becomes its first maintainer."""
    return await projects.create(payload, principal.user_id, db)


@router.get(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Read a project",
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "No such project, or it is private and you are not in it"},
    },
)
async def read_project(
    project_id: ProjectIdDep,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> ProjectRead:
    return await projects.get(project_id, principal.user_id, db)


@router.patch(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Change a project",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only a maintainer may"},
        404: {"description": "No such project, or it is private and you are not in it"},
        409: {"description": "Another project holds that name"},
    },
)
async def update_project(
    project_id: ProjectIdDep,
    payload: ProjectUpdate,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> ProjectRead:
    return await projects.update(project_id, principal.user_id, payload, db)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only a maintainer may"},
        404: {"description": "No such project, or it is private and you are not in it"},
        409: {"description": "Move or delete the project's conversations first"},
    },
)
async def delete_project(
    project_id: ProjectIdDep,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> Response:
    """Soft delete a project; its conversations have to be moved out first."""
    await projects.delete(project_id, principal.user_id, db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{project_id}/members",
    response_model=list[ProjectMemberRead],
    summary="List a project's members",
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "No such project, or it is private and you are not in it"},
    },
)
async def list_members(
    project_id: ProjectIdDep,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> list[ProjectMemberRead]:
    return await projects.members(project_id, principal.user_id, db)


@router.post(
    "/{project_id}/members",
    response_model=ProjectMemberRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a member",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only a maintainer may"},
        404: {"description": "No such project, or it is private and you are not in it"},
        409: {"description": "Already a member"},
    },
)
async def add_member(
    project_id: ProjectIdDep,
    payload: ProjectMemberAdd,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> ProjectMemberRead:
    """Add an account, and answer any pending request of theirs with approval."""
    return await projects.add_member(project_id, principal.user_id, payload, db)


@router.patch(
    "/{project_id}/members/{user_id}",
    response_model=ProjectMemberRead,
    summary="Change a member's role",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only a maintainer may"},
        404: {"description": "No such project or member"},
        409: {"description": "That would leave the project with no maintainer"},
    },
)
async def set_member_role(
    project_id: ProjectIdDep,
    user_id: UserIdDep,
    payload: ProjectMemberUpdate,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> ProjectMemberRead:
    return await projects.set_member_role(project_id, principal.user_id, user_id, payload.role, db)


@router.delete(
    "/{project_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a member",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only a maintainer may"},
        404: {"description": "No such project or member"},
        409: {"description": "That would leave the project with no maintainer"},
    },
)
async def remove_member(
    project_id: ProjectIdDep,
    user_id: UserIdDep,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> Response:
    await projects.remove_member(project_id, principal.user_id, user_id, db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{project_id}/join-requests",
    response_model=JoinRequestRead,
    status_code=status.HTTP_201_CREATED,
    summary="Ask to join a listed project",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "The project is private"},
        404: {"description": "No such project"},
        409: {"description": "Already a member, or a request is already pending"},
    },
)
async def request_to_join(
    project_id: ProjectIdDep,
    payload: JoinRequestCreate,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> JoinRequestRead:
    return await projects.request_to_join(project_id, principal.user_id, payload, db)


@router.get(
    "/{project_id}/join-requests",
    response_model=list[JoinRequestRead],
    summary="List the requests waiting for an answer",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only a maintainer may"},
        404: {"description": "No such project, or it is private and you are not in it"},
    },
)
async def list_join_requests(
    project_id: ProjectIdDep,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> list[JoinRequestRead]:
    return await projects.requests(project_id, principal.user_id, db)


@router.post(
    "/{project_id}/join-requests/{request_id}/decision",
    response_model=JoinRequestRead,
    summary="Approve or reject a request",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only a maintainer may"},
        404: {"description": "No such project or request"},
        409: {"description": "That request was answered already"},
    },
)
async def decide_join_request(
    project_id: ProjectIdDep,
    request_id: JoinRequestIdDep,
    payload: JoinRequestDecision,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> JoinRequestRead:
    """Approving makes the account a member, at the ``member`` role."""
    return await projects.decide(project_id, principal.user_id, request_id, payload.status, db)


@router.delete(
    "/{project_id}/join-requests/{request_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Withdraw your own request",
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "No such project or request of yours"},
        409: {"description": "That request was answered already"},
    },
)
async def cancel_join_request(
    project_id: ProjectIdDep,
    request_id: JoinRequestIdDep,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    projects: ProjectServiceDep,
) -> Response:
    await projects.cancel_request(project_id, principal.user_id, request_id, db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{project_id}/memory",
    response_model=list[MemoryFileRead],
    summary="List the files of a project's memory",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "You can see the project but are not a member"},
        404: {"description": "No such project, or it is private and you are not in it"},
    },
)
async def list_project_memory(
    project_id: ProjectIdDep,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
) -> list[MemoryFileRead]:
    """The memory files the project's conversations have written, the index first."""
    directory = project_memory_dir(settings.SANDBOX_DATA_DIR, project_id)

    return await visible_files(db, project_id, principal.user_id, directory)


@router.get(
    "/{project_id}/memory/{name}",
    response_model=MemoryFileContent,
    summary="Read one file of a project's memory",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "You can see the project but are not a member"},
        404: {"description": "No such project, or no such memory file"},
    },
)
async def read_project_memory(
    project_id: ProjectIdDep,
    name: Annotated[str, Path(max_length=200, description="File name inside the project's memory")],
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
) -> MemoryFileContent:
    directory = project_memory_dir(settings.SANDBOX_DATA_DIR, project_id)

    return await visible_file(db, project_id, principal.user_id, directory, name)
