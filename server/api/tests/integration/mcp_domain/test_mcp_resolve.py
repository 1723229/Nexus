"""The MCP servers a new conversation starts with: merged by name, switched-on only, secrets in place."""

from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.mcp.models import McpBinding, McpServer
from src.modules.mcp.resolve import resolve_for_session
from src.modules.mcp.sealing import seal_secrets
from src.modules.mcp.server_schemas import McpBindingCreate, McpServerCreate, McpServerUpdate
from src.modules.mcp.service import McpService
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


async def test_an_account_with_nothing_starts_with_nothing(db_session: AsyncSession, test_user: dict) -> None:
    got = await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)

    assert (got.mcp_config, got.injected, got.skipped) == ({}, [], [])


async def test_own_and_global_servers_both_arrive_with_their_secrets_in_place(
    db_session: AsyncSession, test_user: dict
) -> None:
    await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    await service.create(_remote(scope="global"), test_user["id"], True, db_session, MASTER)

    got = await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)

    assert got.mcp_config == {
        "files": {"command": "npx", "args": ["-y", "server"], "env": {"TOKEN": "sk-live-secret-value"}},
        "search": {
            "url": "https://mcp.example.com/api",
            "transport": "http",
            "headers": {"Authorization": "Bearer sk-live-header-value"},
            "timeout": 30.0,
        },
    }


async def test_the_record_of_what_was_injected_holds_no_secret(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    got = await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)

    assert "sk-live-secret-value" not in str(got.injected)
    assert [(i["name"], i["mcp_server_id"], i["scope"], i["transport"]) for i in got.injected] == [
        ("files", made.id, "user", "stdio")
    ]
    assert len(got.injected[0]["hash"]) == 64


async def test_the_hash_changes_when_the_server_does(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    before = (await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)).injected[0]["hash"]

    await service.change(made.id, McpServerUpdate(env={"TOKEN": "another"}), test_user["id"], False, db_session, MASTER)
    after = (await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)).injected[0]["hash"]

    assert before != after


async def test_the_accounts_own_server_wins_over_a_global_one_of_the_same_name(
    db_session: AsyncSession, test_user: dict
) -> None:
    await service.create(_stdio(scope="global", command="global-cmd"), test_user["id"], True, db_session, MASTER)
    await service.create(_stdio(command="own-cmd"), test_user["id"], False, db_session, MASTER)

    got = await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)

    assert got.mcp_config["files"]["command"] == "own-cmd"
    assert [i["scope"] for i in got.injected] == ["user"]


async def test_somebody_elses_own_server_never_arrives(db_session: AsyncSession, test_user: dict, test_user_2: dict) -> None:
    await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    got = await resolve_for_session(db_session, test_user_2["id"], "claude-code", MASTER)

    assert got.mcp_config == {}


async def test_a_switched_off_binding_does_not_arrive_and_the_global_one_beneath_it_does(
    db_session: AsyncSession, test_user: dict
) -> None:
    await service.create(_stdio(scope="global", command="global-cmd"), test_user["id"], True, db_session, MASTER)
    await service.create(_stdio(command="own-cmd", enabled=False), test_user["id"], False, db_session, MASTER)

    got = await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)

    assert got.mcp_config["files"]["command"] == "global-cmd"


async def test_a_deleted_definition_does_not_arrive(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    await service.remove(made.id, test_user["id"], False, db_session)

    assert (await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)).mcp_config == {}


async def test_a_project_binding_never_arrives(db_session: AsyncSession, test_user: dict) -> None:
    project = Project(name="p-resolve", created_by=test_user["id"])
    db_session.add(project)
    await db_session.commit()
    db_session.add(ProjectMember(project_id=project.id, user_id=test_user["id"], role="maintainer"))
    server = McpServer(name="proj", created_by=test_user["id"], transport="stdio", config={"command": "x"})
    db_session.add(server)
    await db_session.commit()
    db_session.add(McpBinding(mcp_server_id=server.id, scope="project", name="proj", project_id=project.id))
    await db_session.commit()

    assert (await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)).mcp_config == {}


async def test_both_adapters_receive_the_registered_sse_server(db_session: AsyncSession, test_user: dict) -> None:
    await service.create(_remote(transport="sse"), test_user["id"], False, db_session, MASTER)
    await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    codex = await resolve_for_session(db_session, test_user["id"], "codex", MASTER)
    claude = await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)

    assert codex.mcp_config == claude.mcp_config
    assert codex.mcp_config["search"]["transport"] == "sse"
    assert codex.skipped == []
    assert sorted(claude.mcp_config) == ["files", "search"]
    assert claude.skipped == []


async def test_a_server_whose_secrets_cannot_be_opened_is_left_out_and_reported(
    db_session: AsyncSession, test_user: dict
) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    row = await db_session.get(McpServer, made.id)
    assert row is not None
    row.secrets_ciphertext = seal_secrets("another-master-key-9876543210-abcdef", {"env": {"A": "b"}})
    await db_session.commit()

    got = await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)

    assert got.mcp_config == {}
    assert [s["name"] for s in got.skipped] == ["files"]
    assert "sk-live-secret-value" not in str(got.skipped)


async def test_the_same_definition_bound_globally_and_for_the_account_arrives_once_as_the_accounts_own(
    db_session: AsyncSession, test_user: dict
) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    await service.bind(made.id, McpBindingCreate(scope="global"), test_user["id"], True, db_session, MASTER)

    got = await resolve_for_session(db_session, test_user["id"], "claude-code", MASTER)

    assert [i["scope"] for i in got.injected] == ["user"]
    assert list(got.mcp_config) == ["files"]
