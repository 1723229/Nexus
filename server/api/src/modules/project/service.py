"""Reading and writing projects and their members.

Every write that touches more than one row commits once, at the end of the operation.
Authorization is not decided here: each method asks ``policy`` first, so the rules keep
living in one place.
"""

from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..conversation.models import Conversation
from ..user.models import User
from . import policy
from .exceptions import (
    AccountNotFoundError,
    AlreadyAProjectMemberError,
    MemberNotFoundError,
    ProjectHasConversationsError,
    ProjectMembersChangedError,
    ProjectNameTakenError,
    ProjectOwnerRequiredError,
)
from .models import Project, ProjectMember, ProjectMemberRole
from .schemas import (
    ProjectCandidate,
    ProjectCreate,
    ProjectMemberAdd,
    ProjectMemberRead,
    ProjectMembersUpdate,
    ProjectRead,
    ProjectUpdate,
)


def _project_read(project: Project, my_role: str) -> ProjectRead:
    return ProjectRead(
        my_role=ProjectMemberRole(my_role),
        id=project.id,
        name=project.name,
        description=project.description,
        created_by=project.created_by,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


async def _names(db: AsyncSession, user_ids: Iterable[int]) -> dict[int, tuple[str, str]]:
    """Username and display name of each account, so a list of members shows who they are."""
    wanted = set(user_ids)
    if not wanted:
        return {}
    found = await db.execute(select(User.id, User.username, User.name).where(User.id.in_(wanted)))

    return {int(row.id): (str(row.username), str(row.name)) for row in found.all()}


def _member_read(member: ProjectMember, names: dict[int, tuple[str, str]] | None = None) -> ProjectMemberRead:
    username, name = (names or {}).get(member.user_id, (None, None))

    return ProjectMemberRead(
        username=username,
        name=name,
        project_id=member.project_id,
        user_id=member.user_id,
        role=ProjectMemberRole(member.role),
        added_by=member.added_by,
        created_at=member.created_at,
    )


class ProjectService:
    """Everything a caller can do to a project."""

    async def _name_taken(self, db: AsyncSession, name: str, besides: int | None = None) -> bool:
        query = select(Project.id).where(Project.name == name, Project.is_deleted.is_(False))
        if besides is not None:
            query = query.where(Project.id != besides)

        return (await db.execute(query.limit(1))).scalar_one_or_none() is not None

    async def create(self, payload: ProjectCreate, owner_id: int, db: AsyncSession) -> ProjectRead:
        """Create a project and make its creator the first maintainer, in one transaction."""
        if await self._name_taken(db, payload.name):
            raise ProjectNameTakenError()

        project = Project(
            name=payload.name,
            created_by=owner_id,
            description=payload.description,
        )
        db.add(project)
        await db.flush()

        db.add(
            ProjectMember(
                project_id=project.id,
                user_id=owner_id,
                role=ProjectMemberRole.MAINTAINER.value,
                added_by=owner_id,
            )
        )
        await db.commit()
        await db.refresh(project)

        return _project_read(project, ProjectMemberRole.MAINTAINER.value)

    async def list_visible(
        self, user_id: int, db: AsyncSession, *, offset: int = 0, limit: int = 10
    ) -> tuple[list[ProjectRead], int]:
        """Projects the caller belongs to, with the role held in each one."""
        visible = (
            select(Project, ProjectMember.role)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(Project.is_deleted.is_(False), ProjectMember.user_id == user_id)
        )
        total = await db.scalar(select(func.count()).select_from(visible.subquery()))
        found = await db.execute(visible.order_by(Project.id).offset(offset).limit(limit))
        return [_project_read(project, role) for project, role in found], int(total or 0)

    async def get(self, project_id: int, user_id: int, db: AsyncSession) -> ProjectRead:
        project, role = await policy.membership(db, project_id, user_id)
        return _project_read(project, role)

    async def update(self, project_id: int, user_id: int, payload: ProjectUpdate, db: AsyncSession) -> ProjectRead:
        """Change a project's name or description."""
        await policy.lock_projects(db, {project_id})
        project = await policy.requiring(db, project_id, user_id, ProjectMemberRole.MAINTAINER.value)

        changes = payload.model_dump(exclude_unset=True)
        if (
            "name" in changes
            and changes["name"] != project.name
            and await self._name_taken(db, changes["name"], besides=project_id)
        ):
            raise ProjectNameTakenError()

        if changes:
            await db.execute(update(Project).where(Project.id == project_id).values(**changes))
            await db.commit()
            await db.refresh(project)

        return _project_read(project, ProjectMemberRole.MAINTAINER.value)

    async def delete(self, project_id: int, user_id: int, db: AsyncSession) -> None:
        """Soft delete a project; its conversations have to be moved out first.

        Raises:
            ProjectNotFoundError: The project is gone, or the caller may not see it.
            NotAProjectMaintainerError: The caller is in it, but not a maintainer.
        """
        await policy.lock_projects(db, {project_id})
        await policy.requiring(db, project_id, user_id, ProjectMemberRole.MAINTAINER.value, lock_role=True)
        live = select(Conversation.id).where(Conversation.project_id == project_id, Conversation.is_deleted.is_(False))
        if await db.scalar(select(live.exists())):
            raise ProjectHasConversationsError()
        await db.execute(update(Project).where(Project.id == project_id).values(is_deleted=True, deleted_at=datetime.now(UTC)))
        await db.commit()

    async def members(self, project_id: int, user_id: int, db: AsyncSession) -> list[ProjectMemberRead]:
        await policy.reachable(db, project_id, user_id)
        return await self._read_members(project_id, db)

    async def _read_members(self, project_id: int, db: AsyncSession) -> list[ProjectMemberRead]:
        found = await db.execute(
            select(ProjectMember)
            .where(ProjectMember.project_id == project_id)
            .order_by(ProjectMember.created_at, ProjectMember.user_id)
        )

        members = list(found.scalars().all())
        names = await _names(db, [member.user_id for member in members])

        return [_member_read(member, names) for member in members]

    async def add_member(
        self, project_id: int, caller_id: int, payload: ProjectMemberAdd, db: AsyncSession
    ) -> ProjectMemberRead:
        """Put an account in the project, at the role the caller named."""
        await policy.lock_projects(db, {project_id})
        await policy.requiring_owner(db, project_id, caller_id)

        identifier = User.id == payload.user_id if payload.user_id is not None else User.username == payload.username
        account_id = await db.scalar(select(User.id).where(identifier, User.is_deleted.is_(False)).with_for_update(read=True))
        if account_id is None:
            raise AccountNotFoundError()

        if await policy.role_of(db, project_id, account_id) is not None:
            raise AlreadyAProjectMemberError()

        member = ProjectMember(
            project_id=project_id,
            user_id=account_id,
            role=payload.role.value,
            added_by=caller_id,
        )
        db.add(member)

        await db.commit()
        await db.refresh(member)

        return _member_read(member, await _names(db, [member.user_id]))

    async def set_member_role(
        self, project_id: int, caller_id: int, member_id: int, role: ProjectMemberRole, db: AsyncSession
    ) -> ProjectMemberRead:
        """Change what a member may do, leaving the project at least one maintainer."""
        await policy.lock_projects(db, {project_id})
        project = await policy.requiring_owner(db, project_id, caller_id)

        held = await policy.role_of(db, project_id, member_id)
        if held is None:
            raise MemberNotFoundError()

        if member_id == project.created_by and role is not ProjectMemberRole.MAINTAINER:
            raise ProjectOwnerRequiredError()

        await db.execute(
            update(ProjectMember)
            .where(ProjectMember.project_id == project_id, ProjectMember.user_id == member_id)
            .values(role=role.value)
        )
        await db.commit()

        found = await db.execute(
            select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == member_id)
        )

        updated = found.scalar_one()

        return _member_read(updated, await _names(db, [updated.user_id]))

    async def remove_member(self, project_id: int, caller_id: int, member_id: int, db: AsyncSession) -> None:
        """Take an account out of the project, leaving it at least one maintainer."""
        await policy.lock_projects(db, {project_id})
        project = await policy.requiring_owner(db, project_id, caller_id)

        held = await policy.role_of(db, project_id, member_id)
        if held is None:
            raise MemberNotFoundError()

        if member_id == project.created_by:
            raise ProjectOwnerRequiredError()

        await self._detach_members(project_id, {member_id}, db)
        await db.commit()

    async def candidates(
        self, project_id: int, caller_id: int, db: AsyncSession, *, search: str, offset: int, limit: int
    ) -> tuple[list[ProjectCandidate], int]:
        await policy.requiring_owner(db, project_id, caller_id)
        visible = select(User.id, User.username, User.name).where(User.is_deleted.is_(False))
        if search:
            visible = visible.where(
                or_(User.username.icontains(search, autoescape=True), User.name.icontains(search, autoescape=True))
            )
        total = await db.scalar(select(func.count()).select_from(visible.subquery()))
        rows = await db.execute(visible.order_by(User.username, User.id).offset(offset).limit(limit))
        return [ProjectCandidate(user_id=user_id, username=username, name=name) for user_id, username, name in rows], int(
            total or 0
        )

    async def replace_members(
        self, project_id: int, caller_id: int, payload: ProjectMembersUpdate, db: AsyncSession
    ) -> list[ProjectMemberRead]:
        await policy.lock_projects(db, {project_id})
        project = await policy.requiring_owner(db, project_id, caller_id)
        if project.created_by not in payload.user_ids:
            raise ProjectOwnerRequiredError()
        current = set(await db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)))
        if payload.user_ids != current:
            if payload.expected_user_ids != current:
                raise ProjectMembersChangedError()
            added = payload.user_ids - current
            if added:
                active = await db.scalars(
                    select(User.id)
                    .where(User.id.in_(added), User.is_deleted.is_(False))
                    .order_by(User.id)
                    .with_for_update(read=True)
                )
                if set(active) != added:
                    raise AccountNotFoundError()
                db.add_all(
                    ProjectMember(project_id=project_id, user_id=user_id, added_by=caller_id) for user_id in sorted(added)
                )
            removed = current - payload.user_ids
            if removed:
                await self._detach_members(project_id, removed, db)
        await db.flush()
        members = await self._read_members(project_id, db)
        await db.commit()
        return members

    @staticmethod
    async def _detach_members(project_id: int, member_ids: set[int], db: AsyncSession) -> None:
        await db.execute(
            delete(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id.in_(member_ids))
        )
        # Preserve each creator's history and files under “No project.”
        await db.execute(
            update(Conversation)
            .where(Conversation.project_id == project_id, Conversation.owner_id.in_(member_ids))
            .values(project_id=None)
        )
