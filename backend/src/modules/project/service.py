from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..common.exceptions import PermissionDeniedError, ResourceExistsError, ResourceNotFoundError, ValidationError
from ..team.models import TeamMember
from ..team.policy import TeamRole, can_manage_team
from ..user.models import User
from .models import Project, ProjectMember
from .policy import ProjectRole, can_manage_project
from .schemas import ProjectCreate, ProjectMemberCreate, ProjectMemberUpdate, ProjectUpdate


class ProjectService:
    async def create(self, values: ProjectCreate, user_id: int, db: AsyncSession) -> Project:
        team_role = await db.scalar(
            select(TeamMember.role).where(TeamMember.team_id == values.team_id, TeamMember.user_id == user_id)
        )
        if team_role is None or not can_manage_team(TeamRole(team_role)):
            raise PermissionDeniedError("Only team owners and admins may create projects")
        project = Project(team_id=values.team_id, name=values.name, description=values.description, created_by=user_id)
        db.add(project)
        try:
            await db.flush()
            db.add(ProjectMember(project_id=project.id, user_id=user_id, role=ProjectRole.OWNER.value))
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ResourceExistsError(f"Project '{values.name}' already exists") from error
        await db.refresh(project)
        return project

    async def list_for_user(self, user_id: int, db: AsyncSession) -> list[Project]:
        result = await db.execute(
            select(Project)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(ProjectMember.user_id == user_id)
            .order_by(Project.id)
        )
        return list(result.scalars().all())

    async def update_for_user(
        self, project_id: int, values: ProjectUpdate, user_id: int, db: AsyncSession
    ) -> Project:
        project = await self.get_for_user(project_id, user_id, db)
        role = await self.role_for_user(project_id, user_id, db)
        if not can_manage_project(role):
            raise PermissionDeniedError("Only project owners and editors may update projects")
        if values.context_revision is not None and values.context_revision != project.context_revision:
            raise ResourceExistsError("Project revision conflict")
        if "name" in values.model_fields_set:
            if values.name is None:
                raise ValidationError("Project name cannot be cleared")
            project.name = values.name
        if "description" in values.model_fields_set:
            project.description = values.description
        if "instructions" in values.model_fields_set:
            project.instructions = values.instructions
        if values.model_fields_set - {"context_revision"}:
            project.context_revision += 1
        try:
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ResourceExistsError(f"Project '{values.name}' already exists") from error
        await db.refresh(project)
        return project

    async def delete_for_user(self, project_id: int, user_id: int, db: AsyncSession) -> None:
        project = await self.get_for_user(project_id, user_id, db)
        role = await self.role_for_user(project_id, user_id, db)
        if role != ProjectRole.OWNER:
            raise PermissionDeniedError("Only the project owner may delete a project")
        await db.delete(project)
        await db.commit()

    async def get_for_user(self, project_id: int, user_id: int, db: AsyncSession) -> Project:
        result = await db.execute(
            select(Project)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(Project.id == project_id, ProjectMember.user_id == user_id)
        )
        project = result.scalar_one_or_none()
        if project is None:
            raise ResourceNotFoundError(f"Project {project_id} not found")
        return project

    async def role_for_user(self, project_id: int, user_id: int, db: AsyncSession) -> ProjectRole:
        role = await db.scalar(
            select(ProjectMember.role).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
        )
        if role is None:
            raise ResourceNotFoundError(f"Project {project_id} not found")
        return ProjectRole(role)

    async def add_member(self, project_id: int, values: ProjectMemberCreate, actor_id: int, db: AsyncSession) -> ProjectMember:
        actor_role = await self.role_for_user(project_id, actor_id, db)
        if not can_manage_project(actor_role):
            raise PermissionDeniedError("Only project owners and editors may manage members")
        if values.role == ProjectRole.OWNER and actor_role != ProjectRole.OWNER:
            raise PermissionDeniedError("Only the project owner may add another owner")
        user_exists = await db.scalar(select(User.id).where(User.id == values.user_id, User.is_deleted.is_(False)))
        if user_exists is None:
            raise ResourceNotFoundError(f"User {values.user_id} not found")
        project = await db.get(Project, project_id)
        if project is None:
            raise ResourceNotFoundError("Project not found")
        team_member = await db.scalar(
            select(TeamMember.team_id).where(
                TeamMember.team_id == project.team_id,
                TeamMember.user_id == values.user_id,
            )
        )
        if team_member is None:
            raise PermissionDeniedError("Project members must belong to the project team")
        member = ProjectMember(project_id=project_id, user_id=values.user_id, role=values.role.value)
        db.add(member)
        try:
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ResourceExistsError("User is already a member of this project") from error
        await db.refresh(member)
        return member

    async def remove_member(self, project_id: int, member_id: int, actor_id: int, db: AsyncSession) -> None:
        actor_role = await self.role_for_user(project_id, actor_id, db)
        if not can_manage_project(actor_role):
            raise PermissionDeniedError("Only project owners and editors may manage members")
        target = await db.scalar(
            select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == member_id)
        )
        if target is None:
            raise ResourceNotFoundError("Project member not found")
        if target.role == ProjectRole.OWNER.value:
            raise PermissionDeniedError("The project owner cannot be removed")
        await db.execute(
            delete(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == member_id,
            )
        )
        await db.commit()

    async def update_member(
        self, project_id: int, member_id: int, values: ProjectMemberUpdate, actor_id: int, db: AsyncSession
    ) -> ProjectMember:
        actor_role = await self.role_for_user(project_id, actor_id, db)
        if not can_manage_project(actor_role):
            raise PermissionDeniedError("Only project owners and editors may manage members")
        target = await db.scalar(
            select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == member_id)
        )
        if target is None:
            raise ResourceNotFoundError("Project member not found")
        if target.role == ProjectRole.OWNER.value:
            if member_id != actor_id:
                raise PermissionDeniedError("The project owner role cannot be changed by another member")
            if values.role != ProjectRole.OWNER:
                raise PermissionDeniedError("A project must keep an owner")
        if values.role == ProjectRole.OWNER and actor_role != ProjectRole.OWNER:
            raise PermissionDeniedError("Only the project owner may assign another owner")
        target.role = values.role.value
        await db.commit()
        await db.refresh(target)
        return target

    async def members(self, project_id: int, actor_id: int, db: AsyncSession) -> list[ProjectMember]:
        await self.get_for_user(project_id, actor_id, db)
        result = await db.execute(
            select(ProjectMember)
            .where(ProjectMember.project_id == project_id)
            .order_by(ProjectMember.user_id)
        )
        return list(result.scalars().all())
