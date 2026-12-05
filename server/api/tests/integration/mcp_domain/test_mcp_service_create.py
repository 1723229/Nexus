"""Defining an MCP server and putting it in force, on a real Postgres."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.mcp.exceptions import GlobalMcpAdminOnlyError, McpNameTakenError
from src.modules.mcp.models import McpBinding, McpServer
from src.modules.mcp.sealing import MASK, unseal_secrets
from src.modules.mcp.server_schemas import McpServerCreate
from src.modules.mcp.service import McpService
from src.modules.project.exceptions import NotAProjectMaintainerError
from src.modules.project.models import Project, ProjectMember

MASTER = "a-master-key-for-the-tests-0123456789"
service = McpService()


def _stdio(**change: object) -> McpServerCreate:
    base: dict[str, object] = {
        "name": "files",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "server"],
        "env": {"TOKEN": "sk-live-secret-value"},
    }

    return McpServerCreate(**{**base, **change})


def _remote(**change: object) -> McpServerCreate:
    base: dict[str, object] = {
        "name": "search",
        "transport": "http",
        "url": "https://mcp.example.com/api",
        "headers": {"Authorization": "Bearer sk-live-header-value"},
        "timeout": 30,
    }

    return McpServerCreate(**{**base, **change})


async def test_a_created_server_answers_with_names_and_no_values(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    assert made.name == "files"
    assert made.command == "npx"
    assert made.args == ["-y", "server"]
    assert made.secrets == {"env": {"TOKEN": MASK}}
    assert "sk-live-secret-value" not in made.model_dump_json()
    assert [(b.scope, b.user_id, b.enabled) for b in made.bindings] == [("user", test_user["id"], True)]


async def test_a_remote_server_keeps_its_address_and_timeout_in_the_open(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_remote(), test_user["id"], False, db_session, MASTER)
    row = await db_session.get(McpServer, made.id)

    assert row is not None
    assert row.config == {"url": "https://mcp.example.com/api", "timeout": 30.0}
    assert made.secrets == {"headers": {"Authorization": MASK}}


async def test_the_values_are_sealed_in_the_row_and_open_with_the_master_key(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    row = await db_session.get(McpServer, made.id)

    assert row is not None
    assert row.secrets_ciphertext is not None
    assert "sk-live-secret-value" not in row.secrets_ciphertext
    assert "sk-live-secret-value" not in str(row.config)
    assert unseal_secrets(MASTER, row.secrets_ciphertext) == {"env": {"TOKEN": "sk-live-secret-value"}}


async def test_a_server_with_no_secrets_keeps_no_ciphertext(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(env={}), test_user["id"], False, db_session, MASTER)
    row = await db_session.get(McpServer, made.id)

    assert row is not None
    assert row.secrets_ciphertext is None
    assert made.secrets == {}


async def test_the_same_name_twice_in_one_scope_is_refused_and_leaves_one_server(
    db_session: AsyncSession, test_user: dict
) -> None:
    await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    with pytest.raises(McpNameTakenError):
        await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    servers = (await db_session.execute(select(McpServer))).scalars().all()
    bindings = (await db_session.execute(select(McpBinding))).scalars().all()
    assert len(servers) == 1
    assert len(bindings) == 1


async def test_two_accounts_may_each_keep_a_server_of_the_same_name(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    await service.create(_stdio(), test_user_2["id"], False, db_session, MASTER)

    assert len((await db_session.execute(select(McpBinding))).scalars().all()) == 2


async def test_the_same_name_in_the_own_and_the_global_scope_is_allowed(db_session: AsyncSession, test_user: dict) -> None:
    await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    made = await service.create(_stdio(scope="global"), test_user["id"], True, db_session, MASTER)

    assert made.bindings[0].scope == "global"
    assert made.bindings[0].user_id is None


async def test_an_ordinary_account_cannot_create_a_global_server_and_nothing_is_written(
    db_session: AsyncSession, test_user: dict
) -> None:
    with pytest.raises(GlobalMcpAdminOnlyError):
        await service.create(_stdio(scope="global"), test_user["id"], False, db_session, MASTER)

    assert (await db_session.execute(select(McpServer))).scalars().all() == []


async def test_a_maintainer_creates_a_project_server(db_session: AsyncSession, test_user: dict) -> None:
    project = Project(name="p-mcp", created_by=test_user["id"])
    db_session.add(project)
    await db_session.commit()
    db_session.add(ProjectMember(project_id=project.id, user_id=test_user["id"], role="maintainer"))
    await db_session.commit()

    made = await service.create(_stdio(scope="project", project_id=project.id), test_user["id"], False, db_session, MASTER)

    assert (made.bindings[0].scope, made.bindings[0].project_id, made.bindings[0].user_id) == (
        "project",
        project.id,
        None,
    )


async def test_a_plain_member_cannot_create_a_project_server_and_nothing_is_written(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = Project(name="p-mcp-2", created_by=test_user["id"])
    db_session.add(project)
    await db_session.commit()
    db_session.add(ProjectMember(project_id=project.id, user_id=test_user_2["id"], role="member"))
    await db_session.commit()

    with pytest.raises(NotAProjectMaintainerError):
        await service.create(_stdio(scope="project", project_id=project.id), test_user_2["id"], False, db_session, MASTER)

    assert (await db_session.execute(select(McpServer))).scalars().all() == []


async def test_a_disabled_binding_is_stored_disabled(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(enabled=False), test_user["id"], False, db_session, MASTER)

    assert made.bindings[0].enabled is False
