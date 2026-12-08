"""Project membership grants access and each role defines available actions."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .exceptions import NotAProjectMaintainerError, NotAProjectOwnerError, ProjectNotFoundError
from .models import Project, ProjectMember, ProjectMemberRole

RANK: dict[str, int] = {
    ProjectMemberRole.VIEWER.value: 1,
    ProjectMemberRole.MEMBER.value: 2,
    ProjectMemberRole.MAINTAINER.value: 3,
}
"""How far each role reaches; a caller passes a check by holding one at least this high."""


async def lock_projects(db: AsyncSession, ids: set[int]) -> set[int]:
    """Serialize new conversation references with soft deletion. Return the archived project IDs."""
    rows = await db.execute(
        select(Project.id, Project.is_deleted).where(Project.id.in_(ids)).order_by(Project.id).with_for_update()
    )
    return {project_id for project_id, deleted in rows if deleted}


async def role_of(db: AsyncSession, project_id: int, user_id: int, *, lock: bool = False) -> str | None:
    """The role the account holds in the project, or ``None`` when it holds none."""
    query = (
        select(ProjectMember.role)
        .join(Project, Project.id == ProjectMember.project_id)
        .where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id, Project.is_deleted.is_(False))
    )
    if lock:
        query = query.with_for_update(read=True, of=ProjectMember)
    return await db.scalar(query)


async def reachable(db: AsyncSession, project_id: int, user_id: int) -> Project:
    """The live project for one of its members."""
    project, _ = await membership(db, project_id, user_id)
    return project


async def membership(db: AsyncSession, project_id: int, user_id: int, *, lock_role: bool = False) -> tuple[Project, str]:
    query = (
        select(Project, ProjectMember.role)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(Project.id == project_id, ProjectMember.user_id == user_id, Project.is_deleted.is_(False))
    )
    if lock_role:
        query = query.with_for_update(read=True, of=ProjectMember)
    row = (await db.execute(query)).one_or_none()
    if row is None:
        raise ProjectNotFoundError()
    return row[0], row[1]


async def requiring(db: AsyncSession, project_id: int, user_id: int, minimum: str, *, lock_role: bool = False) -> Project:
    """The project, when the caller holds at least the role named.

    Raises:
        ProjectNotFoundError: The caller cannot see the project.
        NotAProjectMaintainerError: The caller sees it but holds too little.
    """
    project, held = await membership(db, project_id, user_id, lock_role=lock_role)
    if RANK[held] < RANK[minimum]:
        raise NotAProjectMaintainerError()

    return project


async def requiring_owner(db: AsyncSession, project_id: int, user_id: int) -> Project:
    project = await reachable(db, project_id, user_id)
    if project.created_by != user_id:
        raise NotAProjectOwnerError()
    return project
