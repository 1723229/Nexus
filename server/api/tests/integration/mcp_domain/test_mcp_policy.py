"""Who may put an MCP server in force where, and who may change a definition, on a real Postgres."""

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.mcp import policy
from src.modules.mcp.exceptions import GlobalMcpAdminOnlyError, NotAllowedToChangeMcpServerError
from src.modules.project.exceptions import NotAProjectMaintainerError, ProjectMembersOnlyError, ProjectNotFoundError
from src.modules.project.models import Project, ProjectMember


async def accepted(db: AsyncSession, row: Any) -> Any:
    db.add(row)
    await db.commit()

    return row


async def a_project(db: AsyncSession, owner: int, visibility: str = "private") -> int:
    return int((await accepted(db, Project(name=f"p-{owner}-{visibility}", created_by=owner, visibility=visibility))).id)


async def joined(db: AsyncSession, project: int, user: int, role: str) -> None:
    await accepted(db, ProjectMember(project_id=project, user_id=user, role=role))


async def test_a_global_binding_is_written_by_an_administrator(db_session: AsyncSession, test_user: dict) -> None:
    await policy.require_binding_write(db_session, "global", test_user["id"], is_superuser=True)


async def test_a_global_binding_is_refused_to_anybody_else(db_session: AsyncSession, test_user: dict) -> None:
    with pytest.raises(GlobalMcpAdminOnlyError):
        await policy.require_binding_write(db_session, "global", test_user["id"], is_superuser=False)


async def test_an_account_writes_its_own_scope_without_more(db_session: AsyncSession, test_user: dict) -> None:
    await policy.require_binding_write(db_session, "user", test_user["id"], is_superuser=False)


async def test_a_maintainer_writes_the_project_scope(db_session: AsyncSession, test_user: dict) -> None:
    project = await a_project(db_session, test_user["id"])
    await joined(db_session, project, test_user["id"], "maintainer")

    await policy.require_binding_write(db_session, "project", test_user["id"], is_superuser=False, project_id=project)


@pytest.mark.parametrize("role", ["member", "viewer"])
async def test_a_member_below_maintainer_cannot_write_the_project_scope(
    db_session: AsyncSession, test_user: dict, test_user_2: dict, role: str
) -> None:
    project = await a_project(db_session, test_user["id"])
    await joined(db_session, project, test_user_2["id"], role)

    with pytest.raises(NotAProjectMaintainerError):
        await policy.require_binding_write(db_session, "project", test_user_2["id"], is_superuser=False, project_id=project)


async def test_somebody_outside_a_private_project_is_told_it_does_not_exist(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = await a_project(db_session, test_user["id"])

    with pytest.raises(ProjectNotFoundError):
        await policy.require_binding_write(db_session, "project", test_user_2["id"], is_superuser=False, project_id=project)


async def test_somebody_outside_a_listed_project_sees_it_but_cannot_write(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = await a_project(db_session, test_user["id"], visibility="listed")

    with pytest.raises(NotAProjectMaintainerError):
        await policy.require_binding_write(db_session, "project", test_user_2["id"], is_superuser=False, project_id=project)


async def test_a_deleted_project_cannot_be_written(db_session: AsyncSession, test_user: dict) -> None:
    project = await a_project(db_session, test_user["id"])
    await joined(db_session, project, test_user["id"], "maintainer")
    row = await db_session.get(Project, project)
    assert row is not None
    row.is_deleted = True
    await db_session.commit()

    with pytest.raises(ProjectNotFoundError):
        await policy.require_binding_write(db_session, "project", test_user["id"], is_superuser=False, project_id=project)


async def test_a_project_scope_with_no_project_is_a_mistake_of_the_caller_code(
    db_session: AsyncSession, test_user: dict
) -> None:
    with pytest.raises(ValueError):
        await policy.require_binding_write(db_session, "project", test_user["id"], is_superuser=False)
    with pytest.raises(ValueError):
        await policy.require_binding_read(db_session, "project", test_user["id"])


@pytest.mark.parametrize("scope", ["global", "user"])
async def test_the_global_and_own_scopes_are_read_by_anybody(db_session: AsyncSession, test_user: dict, scope: str) -> None:
    await policy.require_binding_read(db_session, scope, test_user["id"])


@pytest.mark.parametrize("role", ["viewer", "member", "maintainer"])
async def test_every_member_reads_the_project_scope(
    db_session: AsyncSession, test_user: dict, test_user_2: dict, role: str
) -> None:
    project = await a_project(db_session, test_user["id"])
    await joined(db_session, project, test_user_2["id"], role)

    await policy.require_binding_read(db_session, "project", test_user_2["id"], project_id=project)


async def test_somebody_outside_a_listed_project_does_not_read_its_servers(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = await a_project(db_session, test_user["id"], visibility="listed")

    with pytest.raises(ProjectMembersOnlyError):
        await policy.require_binding_read(db_session, "project", test_user_2["id"], project_id=project)


async def test_somebody_outside_a_private_project_is_told_it_does_not_exist_on_read(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = await a_project(db_session, test_user["id"])

    with pytest.raises(ProjectNotFoundError):
        await policy.require_binding_read(db_session, "project", test_user_2["id"], project_id=project)


def test_the_creator_changes_their_own_definition() -> None:
    policy.require_definition_write(created_by=3, user_id=3, is_superuser=False)


def test_an_administrator_changes_anybodys_definition() -> None:
    policy.require_definition_write(created_by=3, user_id=9, is_superuser=True)


def test_somebody_else_cannot_change_a_definition() -> None:
    with pytest.raises(NotAllowedToChangeMcpServerError):
        policy.require_definition_write(created_by=3, user_id=9, is_superuser=False)
