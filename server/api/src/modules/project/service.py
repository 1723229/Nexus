"""Reading and writing projects, their members and their join requests.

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
    JoinRequestAlreadyAnsweredError,
    JoinRequestAlreadyPendingError,
    JoinRequestNotFoundError,
    LastMaintainerError,
    MemberNotFoundError,
    ProjectHasConversationsError,
    ProjectNameTakenError,
    ProjectNotFoundError,
    ProjectNotListedError,
)
from .models import JoinRequestStatus, Project, ProjectJoinRequest, ProjectMember, ProjectMemberRole, ProjectVisibility
from .schemas import (
    JoinRequestCreate,
    JoinRequestRead,
    ProjectCreate,
    ProjectMemberAdd,
    ProjectMemberRead,
    ProjectRead,
    ProjectUpdate,
)


def _project_read(project: Project, my_role: str | None = None) -> ProjectRead:
    return ProjectRead(
        my_role=ProjectMemberRole(my_role) if my_role else None,
        id=project.id,
        name=project.name,
        description=project.description,
        visibility=ProjectVisibility(project.visibility),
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


def _request_read(request: ProjectJoinRequest, names: dict[int, tuple[str, str]] | None = None) -> JoinRequestRead:
    username, name = (names or {}).get(request.user_id, (None, None))

    return JoinRequestRead(
        username=username,
        name=name,
        id=request.id,
        project_id=request.project_id,
        user_id=request.user_id,
        message=request.message,
        status=JoinRequestStatus(request.status),
        decided_by=request.decided_by,
        decided_at=request.decided_at,
        created_at=request.created_at,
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
            visibility=payload.visibility.value,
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
        """The projects the caller may see: every listed one, and the private ones they are in."""
        member_of = select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
        visible = select(Project).where(
            Project.is_deleted.is_(False),
            or_(Project.visibility == ProjectVisibility.LISTED.value, Project.id.in_(member_of)),
        )

        total = (await db.execute(select(func.count()).select_from(visible.subquery()))).scalar_one()
        found = await db.execute(visible.order_by(Project.id).offset(offset).limit(limit))
        projects = list(found.scalars().all())
        roles = await db.execute(
            select(ProjectMember.project_id, ProjectMember.role).where(
                ProjectMember.user_id == user_id, ProjectMember.project_id.in_([project.id for project in projects])
            )
        )
        held = {int(row.project_id): str(row.role) for row in roles.all()}

        return [_project_read(project, held.get(project.id)) for project in projects], int(total)

    async def get(self, project_id: int, user_id: int, db: AsyncSession) -> ProjectRead:
        project = await policy.reachable(db, project_id, user_id)

        return _project_read(project, await policy.role_of(db, project_id, user_id))

    async def update(self, project_id: int, user_id: int, payload: ProjectUpdate, db: AsyncSession) -> ProjectRead:
        """Change a project's name, description or visibility."""
        project = await policy.requiring(db, project_id, user_id, ProjectMemberRole.MAINTAINER.value)

        changes = payload.model_dump(exclude_unset=True)
        if (
            "name" in changes
            and changes["name"] != project.name
            and await self._name_taken(db, changes["name"], besides=project_id)
        ):
            raise ProjectNameTakenError()

        if "visibility" in changes:
            changes["visibility"] = ProjectVisibility(changes["visibility"]).value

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

        found = await db.execute(
            select(ProjectMember).where(ProjectMember.project_id == project_id).order_by(ProjectMember.created_at)
        )

        members = list(found.scalars().all())
        names = await _names(db, [member.user_id for member in members])

        return [_member_read(member, names) for member in members]

    async def add_member(
        self, project_id: int, caller_id: int, payload: ProjectMemberAdd, db: AsyncSession
    ) -> ProjectMemberRead:
        """Put an account in the project, at the role the caller named."""
        await policy.lock_projects(db, {project_id})
        await policy.requiring(db, project_id, caller_id, ProjectMemberRole.MAINTAINER.value)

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

        await db.execute(
            update(ProjectJoinRequest)
            .where(
                ProjectJoinRequest.project_id == project_id,
                ProjectJoinRequest.user_id == account_id,
                ProjectJoinRequest.status == JoinRequestStatus.PENDING.value,
            )
            .values(
                status=JoinRequestStatus.APPROVED.value,
                decided_by=caller_id,
                decided_at=datetime.now(UTC),
            )
        )
        await db.commit()
        await db.refresh(member)

        return _member_read(member, await _names(db, [member.user_id]))

    async def require_another_maintainer(self, db: AsyncSession, project_id: int, besides: int) -> int:
        """How many maintainers the project keeps without the account named."""
        found = await db.execute(
            select(func.count())
            .select_from(ProjectMember)
            .where(
                ProjectMember.project_id == project_id,
                ProjectMember.role == ProjectMemberRole.MAINTAINER.value,
                ProjectMember.user_id != besides,
            )
        )

        return int(found.scalar_one())

    async def set_member_role(
        self, project_id: int, caller_id: int, member_id: int, role: ProjectMemberRole, db: AsyncSession
    ) -> ProjectMemberRead:
        """Change what a member may do, leaving the project at least one maintainer."""
        await policy.lock_projects(db, {project_id})
        await policy.requiring(db, project_id, caller_id, ProjectMemberRole.MAINTAINER.value)

        held = await policy.role_of(db, project_id, member_id)
        if held is None:
            raise MemberNotFoundError()

        if held == ProjectMemberRole.MAINTAINER.value and role is not ProjectMemberRole.MAINTAINER:
            if await self.require_another_maintainer(db, project_id, besides=member_id) == 0:
                raise LastMaintainerError()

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
        await policy.requiring(db, project_id, caller_id, ProjectMemberRole.MAINTAINER.value)

        held = await policy.role_of(db, project_id, member_id)
        if held is None:
            raise MemberNotFoundError()

        if held == ProjectMemberRole.MAINTAINER.value:
            if await self.require_another_maintainer(db, project_id, besides=member_id) == 0:
                raise LastMaintainerError()

        await db.execute(
            delete(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == member_id)
        )
        await db.commit()

    async def request_to_join(
        self, project_id: int, user_id: int, payload: JoinRequestCreate, db: AsyncSession
    ) -> JoinRequestRead:
        """Ask to join a listed project; one pending request per account."""
        await policy.lock_projects(db, {project_id})
        found = await db.execute(select(Project).where(Project.id == project_id, Project.is_deleted.is_(False)))
        project = found.scalar_one_or_none()
        if project is None:
            raise ProjectNotFoundError()

        if project.visibility != ProjectVisibility.LISTED.value:
            raise ProjectNotListedError()

        if await policy.role_of(db, project_id, user_id) is not None:
            raise AlreadyAProjectMemberError()

        pending = await db.execute(
            select(ProjectJoinRequest.id).where(
                ProjectJoinRequest.project_id == project_id,
                ProjectJoinRequest.user_id == user_id,
                ProjectJoinRequest.status == JoinRequestStatus.PENDING.value,
            )
        )
        if pending.scalar_one_or_none() is not None:
            raise JoinRequestAlreadyPendingError()

        request = ProjectJoinRequest(project_id=project_id, user_id=user_id, message=payload.message)
        db.add(request)
        await db.commit()
        await db.refresh(request)

        return _request_read(request, await _names(db, [request.user_id]))

    async def requests(self, project_id: int, caller_id: int, db: AsyncSession) -> list[JoinRequestRead]:
        """The requests waiting for a maintainer's answer."""
        await policy.requiring(db, project_id, caller_id, ProjectMemberRole.MAINTAINER.value)

        found = await db.execute(
            select(ProjectJoinRequest)
            .where(ProjectJoinRequest.project_id == project_id, ProjectJoinRequest.status == JoinRequestStatus.PENDING.value)
            .order_by(ProjectJoinRequest.created_at)
        )

        waiting = list(found.scalars().all())
        names = await _names(db, [request.user_id for request in waiting])

        return [_request_read(request, names) for request in waiting]

    async def decide(
        self, project_id: int, caller_id: int, request_id: int, status: JoinRequestStatus, db: AsyncSession
    ) -> JoinRequestRead:
        """Approve or reject a request; approving makes the account a member, in one transaction."""
        await policy.lock_projects(db, {project_id})
        await policy.requiring(db, project_id, caller_id, ProjectMemberRole.MAINTAINER.value)

        if status not in (JoinRequestStatus.APPROVED, JoinRequestStatus.REJECTED):
            raise JoinRequestAlreadyAnsweredError("A request is approved or rejected, not set to another status")

        found = await db.execute(
            select(ProjectJoinRequest)
            .where(ProjectJoinRequest.id == request_id, ProjectJoinRequest.project_id == project_id)
            .execution_options(populate_existing=True)
        )
        request = found.scalar_one_or_none()
        if request is None:
            raise JoinRequestNotFoundError()

        if request.status != JoinRequestStatus.PENDING.value:
            raise JoinRequestAlreadyAnsweredError()

        request.status = status.value
        request.decided_by = caller_id
        request.decided_at = datetime.now(UTC)

        if status is JoinRequestStatus.APPROVED and await policy.role_of(db, project_id, request.user_id) is None:
            db.add(
                ProjectMember(
                    project_id=project_id,
                    user_id=request.user_id,
                    role=ProjectMemberRole.MEMBER.value,
                    added_by=caller_id,
                )
            )

        await db.commit()
        await db.refresh(request)

        return _request_read(request, await _names(db, [request.user_id]))

    async def cancel_request(self, project_id: int, user_id: int, request_id: int, db: AsyncSession) -> None:
        """Withdraw your own pending request."""
        await policy.lock_projects(db, {project_id})
        found = await db.execute(
            select(ProjectJoinRequest)
            .where(ProjectJoinRequest.id == request_id, ProjectJoinRequest.project_id == project_id)
            .execution_options(populate_existing=True)
        )
        request = found.scalar_one_or_none()
        if request is None or request.user_id != user_id:
            raise JoinRequestNotFoundError()

        if request.status != JoinRequestStatus.PENDING.value:
            raise JoinRequestAlreadyAnsweredError()

        request.status = JoinRequestStatus.CANCELLED.value
        await db.commit()
