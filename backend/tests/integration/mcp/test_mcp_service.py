"""MCPService on the real test-stack PostgreSQL: names, sealed credentials, sparse updates, bindings and the stdio rule."""

import json
from uuid import uuid4

import pytest
from crudauth import get_password_hash
from sqlalchemy import func, select

from src.modules.common.exceptions import ResourceExistsError, ValidationError
from src.modules.mcp.credentials import MASK, unseal
from src.modules.mcp.models import MCPBinding, MCPServer
from src.modules.mcp.schemas import MCPBindingCreate, MCPServerCreate
from src.modules.mcp.service import MCPService
from src.modules.project.models import Project, ProjectMember
from src.modules.team.models import Team
from src.modules.user.models import User

URL = "http://127.0.0.1:9/mcp"


@pytest.fixture
def service():
    return MCPService()


def http(name, **config):
    return MCPServerCreate(name=name, transport="http", endpoint=URL, config={"url": URL, **config})


def revealed(server):
    """The config the runtime would use: the stored config with its credentials put back."""
    return MCPService._runtime_server(server)["config"]


async def make_user(session_factory) -> int:
    tag = uuid4().hex[:12]
    async with session_factory() as db:
        user = User(
            name="Mcp User",
            username="user-" + tag,
            email=tag + "@example.com",
            hashed_password=get_password_hash("Password123!"),
        )
        db.add(user)
        await db.commit()
        return user.id


async def make_project(session_factory, owner_id: int, editor_id: int | None = None) -> int:
    tag = uuid4().hex[:12]
    async with session_factory() as db:
        team = Team(name="team-" + tag, created_by=owner_id)
        db.add(team)
        await db.flush()
        project = Project(team_id=team.id, name="project-" + tag, created_by=owner_id)
        db.add(project)
        await db.flush()
        db.add(ProjectMember(project_id=project.id, user_id=owner_id, role="owner"))
        if editor_id is not None:
            db.add(ProjectMember(project_id=project.id, user_id=editor_id, role="editor"))
        await db.commit()
        return project.id


async def create(session_factory, service, user_id, values) -> int:
    async with session_factory() as db:
        return (await service.create_server(values, user_id, db)).id


async def update(session_factory, service, user_id, server_id, values):
    async with session_factory() as db:
        return await service.update_server(server_id, values, user_id, db)


async def bind(session_factory, service, user_id, project_id, server_id):
    async with session_factory() as db:
        return await service.bind(MCPBindingCreate(project_id=project_id, server_id=server_id), user_id, db)


async def stored(session_factory, server_id) -> MCPServer:
    async with session_factory() as db:
        server = await db.get(MCPServer, server_id)
        assert server is not None
        return server


async def bound_names(session_factory, project_id) -> list[str]:
    async with session_factory() as db:
        result = await db.scalars(select(MCPBinding.server_name).where(MCPBinding.project_id == project_id))
        return sorted(result)


async def test_an_owner_cannot_have_two_servers_with_one_name_but_two_owners_can(session_factory, service):
    first, second = await make_user(session_factory), await make_user(session_factory)
    await create(session_factory, service, first, http("docs"))

    with pytest.raises(ResourceExistsError):
        await create(session_factory, service, first, http("docs"))

    other = await create(session_factory, service, second, http("docs"))
    assert (await stored(session_factory, other)).name == "docs"


async def test_credentials_are_stored_sealed_and_the_stored_config_holds_none(session_factory, service):
    owner = await make_user(session_factory)
    secret = "Bearer " + uuid4().hex

    server_id = await create(session_factory, service, owner, http("sealed", headers={"Authorization": secret}))

    row = await stored(session_factory, server_id)
    assert secret not in row.config_json
    assert secret not in row.secrets_ciphertext
    assert json.loads(row.config_json)["headers"] == {"Authorization": MASK}
    assert unseal(row.secrets_ciphertext) == {"headers": {"Authorization": secret}}
    assert revealed(row)["headers"] == {"Authorization": secret}


async def test_an_update_that_does_not_send_a_credential_keeps_it_and_null_removes_it(session_factory, service):
    owner = await make_user(session_factory)
    secret = "Bearer " + uuid4().hex
    server_id = await create(session_factory, service, owner, http("docs", headers={"Authorization": secret}))

    await update(session_factory, service, owner, server_id, {"config": {"url": URL, "title": "Renamed"}})
    kept = await stored(session_factory, server_id)
    assert json.loads(kept.config_json)["title"] == "Renamed"
    assert json.loads(kept.config_json)["headers"] == {"Authorization": MASK}
    assert revealed(kept)["headers"] == {"Authorization": secret}

    await update(session_factory, service, owner, server_id, {"config": {"url": URL, "headers": {"Authorization": MASK}}})
    assert revealed(await stored(session_factory, server_id))["headers"] == {"Authorization": secret}

    await update(session_factory, service, owner, server_id, {"config": {"url": URL, "headers": {"Authorization": None}}})
    removed = await stored(session_factory, server_id)
    assert revealed(removed)["headers"] == {}
    assert removed.secrets_ciphertext == ""


async def test_a_placeholder_with_nothing_stored_is_refused_on_create_and_on_update(session_factory, service):
    owner = await make_user(session_factory)

    with pytest.raises(ValidationError, match="headers.Authorization"):
        await create(session_factory, service, owner, http("first", headers={"Authorization": MASK}))

    server_id = await create(session_factory, service, owner, http("second"))
    with pytest.raises(ValidationError, match="no stored value"):
        await update(session_factory, service, owner, server_id, {"config": {"url": URL, "headers": {"Authorization": MASK}}})


async def test_changing_the_connection_forgets_what_was_learned_from_the_old_one(session_factory, service):
    owner = await make_user(session_factory)
    server_id = await create(session_factory, service, owner, http("docs"))
    learned = json.dumps({"status": "connected", "tools": [{"name": "old"}]})
    async with session_factory() as db:
        row = await db.get(MCPServer, server_id)
        row.runtime_json = learned
        await db.commit()

    await update(session_factory, service, owner, server_id, {"name": "docs-2", "enabled": False})
    assert (await stored(session_factory, server_id)).runtime_json == learned

    await update(session_factory, service, owner, server_id, {"config": {"url": URL, "title": "Changed"}})
    assert (await stored(session_factory, server_id)).runtime_json == "{}"


async def test_renaming_a_server_renames_its_binding(session_factory, service):
    owner = await make_user(session_factory)
    project_id = await make_project(session_factory, owner)
    server_id = await create(session_factory, service, owner, http("before"))
    await bind(session_factory, service, owner, project_id, server_id)
    assert await bound_names(session_factory, project_id) == ["before"]

    await update(session_factory, service, owner, server_id, {"name": "after"})

    assert await bound_names(session_factory, project_id) == ["after"]


async def test_renaming_to_a_name_the_owner_already_uses_is_refused_and_changes_nothing(session_factory, service):
    owner = await make_user(session_factory)
    await create(session_factory, service, owner, http("taken"))
    other = await create(session_factory, service, owner, http("other"))

    with pytest.raises(ResourceExistsError):
        await update(session_factory, service, owner, other, {"name": "taken"})

    assert (await stored(session_factory, other)).name == "other"


async def test_two_different_servers_with_one_name_cannot_be_bound_to_one_project(session_factory, service):
    owner, editor = await make_user(session_factory), await make_user(session_factory)
    project_id = await make_project(session_factory, owner, editor)
    owners_server = await create(session_factory, service, owner, http("shared"))
    editors_server = await create(session_factory, service, editor, http("shared"))
    await bind(session_factory, service, owner, project_id, owners_server)

    with pytest.raises(ResourceExistsError, match="different MCP server"):
        await bind(session_factory, service, editor, project_id, editors_server)

    assert await bound_names(session_factory, project_id) == ["shared"]


async def test_the_same_server_cannot_be_bound_twice(session_factory, service):
    owner = await make_user(session_factory)
    project_id = await make_project(session_factory, owner)
    server_id = await create(session_factory, service, owner, http("docs"))
    await bind(session_factory, service, owner, project_id, server_id)

    with pytest.raises(ResourceExistsError, match="already bound"):
        await bind(session_factory, service, owner, project_id, server_id)


async def test_a_stdio_server_is_refused_when_its_command_is_not_allowed_and_nothing_is_stored(session_factory, service):
    owner = await make_user(session_factory)
    values = MCPServerCreate(name="local", transport="stdio", endpoint="local", config={"command": "echo"})

    with pytest.raises(ValidationError, match="not allowed"):
        await create(session_factory, service, owner, values)

    async with session_factory() as db:
        count = await db.scalar(select(func.count()).select_from(MCPServer).where(MCPServer.created_by == owner))
    assert count == 0


async def test_an_update_cannot_turn_a_server_into_a_stdio_server_with_a_command_that_is_not_allowed(session_factory, service):
    owner = await make_user(session_factory)
    server_id = await create(session_factory, service, owner, http("docs"))

    with pytest.raises(ValidationError, match="not allowed"):
        await update(session_factory, service, owner, server_id, {"transport": "stdio", "config": {"command": "echo"}})

    assert (await stored(session_factory, server_id)).transport == "http"
