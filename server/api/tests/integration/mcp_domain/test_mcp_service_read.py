"""Listing and reading MCP servers: what a caller sees through their bindings, on a real Postgres."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.mcp.exceptions import McpServerNotFoundError
from src.modules.mcp.models import McpBinding, McpServer
from src.modules.mcp.sealing import MASK
from src.modules.mcp.server_schemas import McpServerCreate
from src.modules.mcp.service import McpService
from src.modules.project.models import Project, ProjectMember

MASTER = "a-master-key-for-the-tests-0123456789"
service = McpService()


def _stdio(**change: object) -> McpServerCreate:
    base: dict[str, object] = {
        "name": "files",
        "transport": "stdio",
        "command": "npx",
        "env": {"TOKEN": "sk-live-secret-value"},
    }

    return McpServerCreate(**{**base, **change})


async def a_project(db: AsyncSession, owner: int, name: str, members: dict[int, str]) -> int:
    project = Project(name=name, created_by=owner)
    db.add(project)
    await db.commit()
    for user, role in members.items():
        db.add(ProjectMember(project_id=project.id, user_id=user, role=role))
    await db.commit()

    return int(project.id)


async def test_an_account_lists_its_own_server(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    listed = await service.list_visible(test_user["id"], db_session, MASTER)

    assert [server.id for server in listed] == [made.id]


async def test_nobody_has_nothing_to_list(db_session: AsyncSession, test_user: dict) -> None:
    assert await service.list_visible(test_user["id"], db_session, MASTER) == []


async def test_somebody_elses_own_scope_server_is_not_listed(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    assert await service.list_visible(test_user_2["id"], db_session, MASTER) == []


async def test_a_global_server_is_listed_for_everybody(db_session: AsyncSession, test_user: dict, test_user_2: dict) -> None:
    made = await service.create(_stdio(scope="global"), test_user["id"], True, db_session, MASTER)

    listed = await service.list_visible(test_user_2["id"], db_session, MASTER)

    assert [server.id for server in listed] == [made.id]


async def test_the_list_carries_names_and_no_values(db_session: AsyncSession, test_user: dict) -> None:
    await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    listed = await service.list_visible(test_user["id"], db_session, MASTER)

    assert listed[0].secrets == {"env": {"TOKEN": MASK}}
    assert "sk-live-secret-value" not in listed[0].model_dump_json()


async def test_the_list_runs_oldest_first(db_session: AsyncSession, test_user: dict) -> None:
    first = await service.create(_stdio(name="a"), test_user["id"], False, db_session, MASTER)
    second = await service.create(_stdio(name="b"), test_user["id"], False, db_session, MASTER)

    listed = await service.list_visible(test_user["id"], db_session, MASTER)

    assert [server.id for server in listed] == [first.id, second.id]


async def test_a_deleted_definition_is_neither_listed_nor_read(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    row = await db_session.get(McpServer, made.id)
    assert row is not None
    row.is_deleted = True
    await db_session.commit()

    assert await service.list_visible(test_user["id"], db_session, MASTER) == []
    with pytest.raises(McpServerNotFoundError):
        await service.get_visible(made.id, test_user["id"], db_session, MASTER)


async def test_a_member_sees_the_project_server_and_an_outsider_does_not(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = await a_project(db_session, test_user["id"], "p-read-1", {test_user["id"]: "maintainer"})
    made = await service.create(_stdio(scope="project", project_id=project), test_user["id"], False, db_session, MASTER)

    assert [s.id for s in await service.list_visible(test_user["id"], db_session, MASTER)] == [made.id]
    assert await service.list_visible(test_user_2["id"], db_session, MASTER) == []
    with pytest.raises(McpServerNotFoundError):
        await service.get_visible(made.id, test_user_2["id"], db_session, MASTER)


async def test_a_viewer_sees_the_project_server(db_session: AsyncSession, test_user: dict, test_user_2: dict) -> None:
    project = await a_project(
        db_session, test_user["id"], "p-read-2", {test_user["id"]: "maintainer", test_user_2["id"]: "viewer"}
    )
    made = await service.create(_stdio(scope="project", project_id=project), test_user["id"], False, db_session, MASTER)

    assert [s.id for s in await service.list_visible(test_user_2["id"], db_session, MASTER)] == [made.id]


async def test_a_listed_project_does_not_show_its_servers_to_a_non_member(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = Project(name="p-read-listed", created_by=test_user["id"], visibility="listed")
    db_session.add(project)
    await db_session.commit()
    db_session.add(ProjectMember(project_id=project.id, user_id=test_user["id"], role="maintainer"))
    await db_session.commit()
    await service.create(_stdio(scope="project", project_id=project.id), test_user["id"], False, db_session, MASTER)

    assert await service.list_visible(test_user_2["id"], db_session, MASTER) == []


async def test_a_deleted_project_takes_its_server_out_of_sight(db_session: AsyncSession, test_user: dict) -> None:
    project = await a_project(db_session, test_user["id"], "p-read-3", {test_user["id"]: "maintainer"})
    made = await service.create(_stdio(scope="project", project_id=project), test_user["id"], False, db_session, MASTER)
    row = await db_session.get(Project, project)
    assert row is not None
    row.is_deleted = True
    await db_session.commit()

    assert await service.list_visible(test_user["id"], db_session, MASTER) == []
    with pytest.raises(McpServerNotFoundError):
        await service.get_visible(made.id, test_user["id"], db_session, MASTER)


async def test_a_caller_sees_only_the_bindings_they_may_see(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    made = await service.create(_stdio(scope="global"), test_user["id"], True, db_session, MASTER)
    db_session.add(McpBinding(mcp_server_id=made.id, scope="user", name="files", user_id=test_user_2["id"]))
    await db_session.commit()

    seen_by_first = await service.get_visible(made.id, test_user["id"], db_session, MASTER)
    seen_by_second = await service.get_visible(made.id, test_user_2["id"], db_session, MASTER)

    assert [b.scope for b in seen_by_first.bindings] == ["global"]
    assert [b.scope for b in seen_by_second.bindings] == ["global", "user"]


async def test_an_id_nobody_used_answers_not_found(db_session: AsyncSession, test_user: dict) -> None:
    with pytest.raises(McpServerNotFoundError):
        await service.get_visible(999_999, test_user["id"], db_session, MASTER)


async def test_somebody_elses_server_answers_the_same_as_one_nobody_made(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    with pytest.raises(McpServerNotFoundError) as other:
        await service.get_visible(made.id, test_user_2["id"], db_session, MASTER)
    with pytest.raises(McpServerNotFoundError) as unused:
        await service.get_visible(999_999, test_user_2["id"], db_session, MASTER)

    assert type(other.value) is type(unused.value)
