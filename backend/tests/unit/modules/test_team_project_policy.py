import pytest

from src.modules.project.policy import ProjectRole, can_manage_project, can_read_project
from src.modules.team.policy import TeamRole, can_manage_team, can_read_team


@pytest.mark.parametrize(
    ("role", "expected"),
    [(TeamRole.OWNER, True), (TeamRole.ADMIN, True), (TeamRole.MEMBER, False)],
)
def test_team_management_requires_owner_or_admin(role: TeamRole, expected: bool) -> None:
    assert can_manage_team(role) is expected


def test_team_members_can_read_team() -> None:
    assert can_read_team(TeamRole.MEMBER)


@pytest.mark.parametrize(
    ("role", "expected"),
    [(ProjectRole.OWNER, True), (ProjectRole.EDITOR, True), (ProjectRole.VIEWER, False)],
)
def test_project_management_requires_owner_or_editor(role: ProjectRole, expected: bool) -> None:
    assert can_manage_project(role) is expected


def test_project_viewers_can_read_project() -> None:
    assert can_read_project(ProjectRole.VIEWER)
