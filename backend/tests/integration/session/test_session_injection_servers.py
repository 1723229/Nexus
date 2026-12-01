"""Injection on the real test-stack PostgreSQL: MCP servers a session is given, and the fingerprint of it all."""

import re
from uuid import uuid4

import pytest

from src.infrastructure.acp.mcp_servers import SkippedServer
from src.modules.conversation.models import Conversation
from src.modules.mcp.credentials import MASK
from src.modules.mcp.models import MCPBinding, MCPServer
from src.modules.mcp.schemas import MCPServerCreate
from src.modules.mcp.service import MCPService
from src.modules.project.models import Project
from src.modules.session.injection import UNREADABLE, load_injection

URL = "http://127.0.0.1:9/mcp"
SECRET = "Bearer hdr-secret-value"


@pytest.fixture
async def conversation(session_factory, make_conversation) -> Conversation:
    conversation_id = await make_conversation()
    async with session_factory() as db:
        row = await db.get(Conversation, conversation_id)
        assert row is not None
        return row


async def other_project(session_factory, conversation) -> int:
    async with session_factory() as db:
        project = await db.get(Project, conversation.project_id)
        assert project is not None
        other = Project(team_id=project.team_id, name="other-" + uuid4().hex[:8], created_by=conversation.created_by)
        db.add(other)
        await db.commit()
        return other.id


async def add_server(session_factory, conversation, name, *, bound=True, project_id=None, **config) -> int:
    """A server made through the service, so its credentials are sealed as in use; bound to the project unless bound=False."""
    values = MCPServerCreate(name=name, transport="http", endpoint=URL, config={"url": URL, **config})
    async with session_factory() as db:
        server = await MCPService().create_server(values, conversation.created_by, db)
        if bound:
            target = project_id or conversation.project_id
            binding = MCPBinding(project_id=target, server_id=server.id, server_name=name, created_by=conversation.created_by)
            db.add(binding)
            await db.commit()
        return server.id


async def change(session_factory, conversation, server_id, values) -> None:
    async with session_factory() as db:
        await MCPService().update_server(server_id, values, conversation.created_by, db)


async def inject(session_factory, conversation):
    async with session_factory() as db:
        return await load_injection(db, conversation)


async def test_a_bound_enabled_server_comes_in_with_its_credentials_put_back(session_factory, conversation):
    await add_server(session_factory, conversation, "docs", headers={"Authorization": SECRET})

    given = await inject(session_factory, conversation)

    (spec,) = given.mcp_servers
    assert (spec.name, spec.transport) == ("docs", "http")
    assert spec.config["url"] == URL
    assert spec.config["headers"] == {"Authorization": SECRET}
    assert given.unreadable == ()


async def test_a_server_that_is_disabled_unbound_or_bound_to_another_project_is_left_out(session_factory, conversation):
    elsewhere = await other_project(session_factory, conversation)
    await add_server(session_factory, conversation, "on")
    off = await add_server(session_factory, conversation, "off")
    await change(session_factory, conversation, off, {"enabled": False})
    await add_server(session_factory, conversation, "unbound", bound=False)
    await add_server(session_factory, conversation, "elsewhere", project_id=elsewhere)

    given = await inject(session_factory, conversation)

    assert [spec.name for spec in given.mcp_servers] == ["on"]
    assert given.unreadable == ()


async def test_a_server_whose_stored_configuration_cannot_be_read_is_reported_and_the_others_still_come_in(
    session_factory, conversation
):
    await add_server(session_factory, conversation, "good")
    bad_json = await add_server(session_factory, conversation, "bad-json", headers={"Authorization": SECRET})
    not_object = await add_server(session_factory, conversation, "not-object")
    bad_secrets = await add_server(session_factory, conversation, "bad-secrets", headers={"Authorization": SECRET})
    breakage = {
        bad_json: ("config_json", "{not json"),
        not_object: ("config_json", "[1, 2]"),
        bad_secrets: ("secrets_ciphertext", "garbage"),
    }
    async with session_factory() as db:
        for server_id, (column, value) in breakage.items():
            setattr(await db.get(MCPServer, server_id), column, value)
        await db.commit()

    given = await inject(session_factory, conversation)

    assert [spec.name for spec in given.mcp_servers] == ["good"]
    assert list(given.unreadable) == [
        SkippedServer("bad-json", UNREADABLE),
        SkippedServer("not-object", UNREADABLE),
        SkippedServer("bad-secrets", UNREADABLE),
    ]
    assert SECRET not in repr(given)


async def test_the_fingerprint_is_the_same_for_the_same_input_and_looks_like_a_digest(session_factory, conversation):
    await add_server(session_factory, conversation, "docs", headers={"Authorization": SECRET})

    first = await inject(session_factory, conversation)
    second = await inject(session_factory, conversation)

    assert first.fingerprint == second.fingerprint
    assert re.fullmatch("[0-9a-f]{64}", first.fingerprint)


async def test_the_fingerprint_follows_what_is_given_and_returns_when_it_is_taken_away(session_factory, conversation):
    nothing = (await inject(session_factory, conversation)).fingerprint
    server = await add_server(session_factory, conversation, "docs")
    with_server = (await inject(session_factory, conversation)).fingerprint
    assert with_server != nothing

    await change(session_factory, conversation, server, {"config": {"url": URL, "title": "Changed"}})
    changed = (await inject(session_factory, conversation)).fingerprint
    assert changed not in {nothing, with_server}

    await change(session_factory, conversation, server, {"enabled": False})
    assert (await inject(session_factory, conversation)).fingerprint == nothing


async def test_resending_the_same_configuration_does_not_change_the_fingerprint(session_factory, conversation):
    server = await add_server(session_factory, conversation, "docs", headers={"Authorization": SECRET})
    before = (await inject(session_factory, conversation)).fingerprint

    await change(session_factory, conversation, server, {"config": {"url": URL, "headers": {"Authorization": MASK}}})

    assert (await inject(session_factory, conversation)).fingerprint == before


async def test_changing_a_credential_changes_the_fingerprint(session_factory, conversation):
    server = await add_server(session_factory, conversation, "docs", headers={"Authorization": SECRET})
    before = (await inject(session_factory, conversation)).fingerprint

    await change(
        session_factory, conversation, server, {"config": {"url": URL, "headers": {"Authorization": "Bearer another"}}}
    )

    assert (await inject(session_factory, conversation)).fingerprint != before
