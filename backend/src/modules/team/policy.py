from enum import StrEnum


class TeamRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


def can_read_team(role: TeamRole | str) -> bool:
    """Every team member may read the team and its membership."""
    return role in {TeamRole.OWNER, TeamRole.ADMIN, TeamRole.MEMBER}


def can_manage_team(role: TeamRole | str) -> bool:
    """Owners and admins may manage a team's projects and members."""
    return role in {TeamRole.OWNER, TeamRole.ADMIN}
