from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..common.exceptions import PermissionDeniedError, ResourceExistsError, ResourceNotFoundError
from ..user.models import User
from .models import Team, TeamMember
from .policy import TeamRole, can_manage_team
from .schemas import TeamCreate, TeamMemberCreate, TeamMemberUpdate


class TeamService:
    async def create(self, values: TeamCreate, user_id: int, db: AsyncSession) -> Team:
        team = Team(name=values.name, description=values.description, created_by=user_id)
        db.add(team)
        try:
            await db.flush()
            db.add(TeamMember(team_id=team.id, user_id=user_id, role=TeamRole.OWNER.value))
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ResourceExistsError(f"Team '{values.name}' already exists") from error
        await db.refresh(team)
        return team

    async def list_for_user(self, user_id: int, db: AsyncSession) -> list[Team]:
        result = await db.execute(
            select(Team).join(TeamMember, TeamMember.team_id == Team.id).where(TeamMember.user_id == user_id).order_by(Team.id)
        )
        return list(result.scalars().all())

    async def get_for_user(self, team_id: int, user_id: int, db: AsyncSession) -> Team:
        result = await db.execute(
            select(Team)
            .join(TeamMember, TeamMember.team_id == Team.id)
            .where(Team.id == team_id, TeamMember.user_id == user_id)
        )
        team = result.scalar_one_or_none()
        if team is None:
            raise ResourceNotFoundError(f"Team {team_id} not found")
        return team

    async def role_for_user(self, team_id: int, user_id: int, db: AsyncSession) -> TeamRole:
        role = await db.scalar(select(TeamMember.role).where(TeamMember.team_id == team_id, TeamMember.user_id == user_id))
        if role is None:
            raise ResourceNotFoundError(f"Team {team_id} not found")
        return TeamRole(role)

    async def add_member(self, team_id: int, values: TeamMemberCreate, actor_id: int, db: AsyncSession) -> TeamMember:
        actor_role = await self.role_for_user(team_id, actor_id, db)
        if not can_manage_team(actor_role):
            raise PermissionDeniedError("Only team owners and admins may manage members")
        if values.role == TeamRole.OWNER and actor_role != TeamRole.OWNER:
            raise PermissionDeniedError("Only the team owner may add another owner")
        if await db.scalar(select(User.id).where(User.id == values.user_id, User.is_deleted.is_(False))) is None:
            raise ResourceNotFoundError(f"User {values.user_id} not found")
        member = TeamMember(team_id=team_id, user_id=values.user_id, role=values.role.value)
        db.add(member)
        try:
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ResourceExistsError("User is already a member of this team") from error
        await db.refresh(member)
        return member

    async def remove_member(self, team_id: int, member_id: int, actor_id: int, db: AsyncSession) -> None:
        actor_role = await self.role_for_user(team_id, actor_id, db)
        if not can_manage_team(actor_role):
            raise PermissionDeniedError("Only team owners and admins may manage members")
        target = await db.scalar(select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == member_id))
        if target is None:
            raise ResourceNotFoundError("Team member not found")
        if target.role == TeamRole.OWNER.value:
            raise PermissionDeniedError("The team owner cannot be removed")
        await db.execute(delete(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == member_id))
        await db.commit()

    async def update_member(
        self, team_id: int, member_id: int, values: TeamMemberUpdate, actor_id: int, db: AsyncSession
    ) -> TeamMember:
        actor_role = await self.role_for_user(team_id, actor_id, db)
        if not can_manage_team(actor_role):
            raise PermissionDeniedError("Only team owners and admins may manage members")
        target = await db.scalar(select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == member_id))
        if target is None:
            raise ResourceNotFoundError("Team member not found")
        if target.role == TeamRole.OWNER.value:
            if member_id != actor_id:
                raise PermissionDeniedError("The team owner role cannot be changed by another member")
            if values.role != TeamRole.OWNER:
                raise PermissionDeniedError("A team must keep an owner")
        if values.role == TeamRole.OWNER and actor_role != TeamRole.OWNER:
            raise PermissionDeniedError("Only the team owner may assign another owner")
        target.role = values.role.value
        await db.commit()
        await db.refresh(target)
        return target

    async def members(self, team_id: int, actor_id: int, db: AsyncSession) -> list[TeamMember]:
        await self.get_for_user(team_id, actor_id, db)
        result = await db.execute(select(TeamMember).where(TeamMember.team_id == team_id).order_by(TeamMember.user_id))
        return list(result.scalars().all())
