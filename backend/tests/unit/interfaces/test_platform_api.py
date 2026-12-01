import pytest
import pytest_asyncio
from crudauth import Principal, get_password_hash
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.infrastructure.auth.dependencies import get_current_principal, get_current_user
from src.infrastructure.config.settings import settings
from src.infrastructure.database.session import Base, async_session
from src.interfaces.main import app
from src.modules.user.models import User


@pytest_asyncio.fixture
async def platform_client():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with sessions() as db:
        user = User(
            name="Platform User",
            username="platform-user",
            email="platform@example.com",
            hashed_password=get_password_hash("Password123!"),
            profile_image_url="https://example.com/avatar.png",
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

    async def override_db():
        async with sessions() as session:
            yield session

    async def override_principal():
        return Principal(user_id=user.id, transport="session", is_superuser=False)

    async def override_user():
        return {"id": user.id, "name": user.name, "username": user.username, "email": user.email}

    app.dependency_overrides[async_session] = override_db
    app.dependency_overrides[get_current_principal] = override_principal
    app.dependency_overrides[get_current_user] = override_user
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides = {}
        await engine.dispose()


@pytest.mark.asyncio
async def test_platform_core_flow(platform_client: AsyncClient):
    team = await platform_client.post("/api/teams/", json={"name": "Platform"})
    assert team.status_code == 201

    project = await platform_client.post("/api/projects/", json={"team_id": team.json()["id"], "name": "Console"})
    assert project.status_code == 201

    conversation = await platform_client.post(
        "/api/conversations/", json={"project_id": project.json()["id"], "title": "First chat"}
    )
    assert conversation.status_code == 201

    compat_projects = await platform_client.get("/api/projects")
    assert compat_projects.status_code == 200
    assert compat_projects.json()["projects"][0]["id"] == str(project.json()["id"])

    compat_endpoints = await platform_client.get("/api/endpoints")
    assert compat_endpoints.status_code == 200
    assert "dsh" in compat_endpoints.json()

    title = await platform_client.get(f"/api/convos/gen_title/{conversation.json()['id']}")
    assert title.status_code == 200
    assert title.json()["title"] == "First chat"

    tool_calls = await platform_client.get("/api/agents/tools/calls", params={"conversationId": conversation.json()["id"]})
    assert tool_calls.status_code == 200
    assert tool_calls.json() == []

    providers = await platform_client.get("/api/acp/providers")
    assert providers.status_code == 200
    assert {item["provider"] for item in providers.json()["providers"]} == {"dsh"}

    agent = await platform_client.post(
        "/api/agents/",
        json={"name": "Default DSH", "provider": "dsh", "config": {"mode": "default"}},
    )
    assert agent.status_code == 201
    tested = await platform_client.post(f"/api/agents/{agent.json()['id']}/test")
    assert tested.status_code == 200
    assert tested.json()["provider"] == "dsh"

    credential = await platform_client.post(
        "/api/provider-credentials/",
        json={"provider": "dsh", "label": "primary", "token": "secret-token"},
    )
    assert credential.status_code == 201
    assert "token" not in credential.json()

    saved_key = await platform_client.put(
        "/api/keys",
        json={"provider": "dsh", "label": "primary", "token": "rotated-token"},
    )
    assert saved_key.status_code == 200
    assert saved_key.json()["provider"] == "dsh"
    assert "secret_ciphertext" not in saved_key.json()

    version = await platform_client.post(
        f"/api/agents/{agent.json()['id']}/versions",
        json={"config": {"temperature": 0}},
    )
    assert version.status_code == 201
    published = await platform_client.post(f"/api/agents/{agent.json()['id']}/versions/{version.json()['id']}/publish")
    assert published.status_code == 200

    agent_conversation = await platform_client.post(
        "/api/conversations/",
        json={"project_id": project.json()["id"], "title": "Agent chat", "agent_id": agent.json()["id"]},
    )
    assert agent_conversation.status_code == 201
    assert agent_conversation.json()["provider"] == "dsh"

    refused = await platform_client.post(
        "/api/mcp/servers",
        json={"name": "local-tools", "transport": "stdio", "endpoint": "local", "config": {"command": "echo"}},
    )
    assert refused.status_code == 422  # no stdio command is allowed until the deployment lists one

    mcp_server = await platform_client.post(
        "/api/mcp/servers",
        json={
            "name": "remote-tools",
            "transport": "http",
            "endpoint": "http://127.0.0.1:9/mcp",
            "config": {"url": "http://127.0.0.1:9/mcp", "headers": {"Authorization": "Bearer secret-token"}},
        },
    )
    assert mcp_server.status_code == 201
    assert "secret-token" not in mcp_server.text
    binding = await platform_client.post(
        "/api/mcp/bindings",
        json={"project_id": project.json()["id"], "server_id": mcp_server.json()["id"]},
    )
    assert binding.status_code == 201

    skill = await platform_client.post(
        "/api/skills/",
        json={"name": "review", "content": "Review changed files"},
    )
    assert skill.status_code == 201
    versions = await platform_client.get(f"/api/skills/{skill.json()['id']}/versions")
    assert versions.status_code == 200
    first = versions.json()[0]
    assert first["state"] == "published"  # what its owner saves is live at once

    evolved_skill = await platform_client.post(
        f"/api/skills/versions/{first['id']}/evolve",
        json={"content": "Review changed files and report evidence", "reason": "Improve evidence quality"},
    )
    assert evolved_skill.status_code == 201
    assert evolved_skill.json()["parent_version_id"] == first["id"]
    assert evolved_skill.json()["state"] == "draft"  # a proposed version is not
    proposed = evolved_skill.json()["id"]
    published_early = await platform_client.post(f"/api/skills/versions/{proposed}/publish")
    assert published_early.status_code == 422  # it needs an evaluation first
    evaluated = await platform_client.post(
        f"/api/skills/versions/{proposed}/evaluate",
        json={"score": 95, "feedback": "deterministic"},
    )
    assert evaluated.status_code == 201
    evaluations = await platform_client.get(f"/api/skills/versions/{proposed}/evaluations")
    assert evaluations.status_code == 200
    assert evaluations.json()[0]["score"] == 95
    published_skill = await platform_client.post(f"/api/skills/versions/{proposed}/publish")
    assert published_skill.status_code == 200
    states = {v["id"]: v["state"] for v in (await platform_client.get(f"/api/skills/{skill.json()['id']}/versions")).json()}
    assert states == {first["id"]: "archived", proposed: "published"}  # one live version
    archived_skill = await platform_client.post(f"/api/skills/versions/{proposed}/archive")
    assert archived_skill.status_code == 200

    attachment = await platform_client.post(
        "/api/files/",
        data={"project_id": str(project.json()["id"])},
        files={"file": ("../notes.txt", b"notes", "text/plain")},
    )
    assert attachment.status_code == 201
    assert attachment.json()["filename"] == "notes.txt"

    assert (await platform_client.get("/api/notifications/")).status_code == 200
    assert (await platform_client.get("/api/market/assets")).status_code == 200


@pytest.mark.asyncio
async def test_chat_compatibility_contract(platform_client: AsyncClient):
    config = await platform_client.get("/api/config")
    assert config.status_code == 200
    assert isinstance(config.json()["appTitle"], str)
    assert config.json()["interface"]["messageAuthor"] == "whenDifferent"
    assert config.json()["interface"]["conversationIcons"] is False
    assert config.json()["interface"]["modelSelect"] is True

    endpoints = await platform_client.get("/api/endpoints")
    assert endpoints.status_code == 200
    assert set(endpoints.json()) == {"dsh", "agents"}
    assert endpoints.json()["dsh"]["order"] < endpoints.json()["agents"]["order"]
    efforts = endpoints.json()["dsh"]["customParams"]["paramDefinitions"][0]["options"]
    assert "off" in efforts and "none" not in efforts

    team = await platform_client.post("/api/teams/", json={"name": "Compat Team"})
    project = await platform_client.post("/api/projects/", json={"team_id": team.json()["id"], "name": "Compat Project"})
    created = await platform_client.post(
        "/api/convos", json={"projectId": project.json()["id"], "title": "Compat chat", "endpoint": "dsh"}
    )
    assert created.status_code == 200
    conversation_id = created.json()["conversationId"]

    message = await platform_client.post(
        f"/api/conversations/{conversation_id}/messages", json={"content": "hello from compat"}
    )
    assert message.status_code == 201

    messages = await platform_client.get(f"/api/convos/{conversation_id}/messages")
    assert messages.status_code == 200
    assert messages.json()[0]["conversationId"] == conversation_id
    assert messages.json()[0]["text"] == "hello from compat"

    renamed = await platform_client.patch(f"/api/convos/{conversation_id}", json={"title": "Renamed compat chat"})
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Renamed compat chat"

    edited = await platform_client.patch(
        f"/api/messages/{messages.json()[0]['messageId']}", json={"text": "edited from compat"}
    )
    assert edited.status_code == 200
    assert edited.json()["text"] == "edited from compat"


@pytest.mark.asyncio
async def test_message_search_contract_is_paginated_and_scoped(platform_client: AsyncClient):
    team = await platform_client.post("/api/teams/", json={"name": "Search Team"})
    project = await platform_client.post("/api/projects/", json={"team_id": team.json()["id"], "name": "Search Project"})
    conversation = await platform_client.post(
        "/api/conversations/", json={"project_id": project.json()["id"], "title": "Search chat"}
    )
    conversation_id = conversation.json()["id"]
    await platform_client.post(f"/api/conversations/{conversation_id}/messages", json={"content": "alpha needle"})
    await platform_client.post(f"/api/conversations/{conversation_id}/messages", json={"content": "beta needle"})

    first_page = await platform_client.get("/api/messages", params={"search": "needle", "pageSize": 1})
    assert first_page.status_code == 200
    assert len(first_page.json()["messages"]) == 1
    assert first_page.json()["nextCursor"] == "1"

    second_page = await platform_client.get(
        "/api/messages", params={"search": "needle", "pageSize": 1, "cursor": first_page.json()["nextCursor"]}
    )
    assert second_page.status_code == 200
    assert len(second_page.json()["messages"]) == 1
    assert second_page.json()["nextCursor"] is None
    assert {item["text"] for item in [*first_page.json()["messages"], *second_page.json()["messages"]]} == {
        "alpha needle",
        "beta needle",
    }


@pytest.mark.asyncio
async def test_chat_catalog_uses_configured_provider_filter_and_default(platform_client: AsyncClient, monkeypatch):
    monkeypatch.setattr(settings, "ACP_DEFAULT_PROVIDER", "codex")
    monkeypatch.setattr(settings, "ACP_ENABLED_PROVIDERS", "codex,dsh")

    config = await platform_client.get("/api/config")
    endpoints = await platform_client.get("/api/endpoints")

    assert set(config.json()["endpoints"]) == {"codex", "dsh", "agents"}
    assert set(endpoints.json()) == {"codex", "dsh", "agents"}
    assert endpoints.json()["codex"]["order"] == 0
    assert endpoints.json()["dsh"]["order"] == 1


@pytest.mark.asyncio
async def test_conversation_rejects_disabled_provider(platform_client: AsyncClient, monkeypatch):
    team = await platform_client.post("/api/teams/", json={"name": "Provider Team"})
    project = await platform_client.post("/api/projects/", json={"team_id": team.json()["id"], "name": "Provider Project"})
    monkeypatch.setattr(settings, "ACP_DEFAULT_PROVIDER", "codex")
    monkeypatch.setattr(settings, "ACP_ENABLED_PROVIDERS", "codex")

    default_conversation = await platform_client.post(
        "/api/convos", json={"projectId": project.json()["id"], "title": "Configured default"}
    )

    monkeypatch.setattr(settings, "ACP_ENABLED_PROVIDERS", "dsh")

    conversation = await platform_client.post(
        "/api/conversations/",
        json={"project_id": project.json()["id"], "title": "Disabled", "provider": "codex"},
    )

    assert default_conversation.status_code == 200
    assert default_conversation.json()["provider"] == "codex"
    assert conversation.status_code == 422


@pytest.mark.asyncio
async def test_chat_project_compatibility_contract(platform_client: AsyncClient):
    created = await platform_client.post(
        "/api/projects",
        json={"name": "Client project", "description": "A project", "instructions": "Use concise answers"},
    )
    assert created.status_code == 201
    project = created.json()
    assert project["_id"] == project["id"]
    assert project["instructions"] == "Use concise answers"
    assert project["contextRevision"] == 0

    fetched = await platform_client.get(f"/api/projects/{project['_id']}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Client project"

    updated = await platform_client.patch(
        f"/api/projects/{project['_id']}",
        json={"name": "Renamed project", "contextRevision": 0},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Renamed project"
    assert updated.json()["contextRevision"] == 1
    assert updated.json()["instructions"] == "Use concise answers"

    stale = await platform_client.patch(
        f"/api/projects/{project['_id']}",
        json={"description": "stale", "contextRevision": 0},
    )
    assert stale.status_code == 409

    invalid_cursor = await platform_client.get("/api/projects?cursor=-1")
    assert invalid_cursor.status_code == 422

    conversation = await platform_client.post(
        "/api/conversations/",
        json={"project_id": project["id"], "title": "Move me"},
    )
    assert conversation.status_code == 201
    first_project = await platform_client.post("/api/projects", json={"name": "Second project"})
    assert first_project.status_code == 201
    moved = await platform_client.put(
        f"/api/projects/conversations/{conversation.json()['id']}",
        json={"projectId": first_project.json()["id"]},
    )
    assert moved.status_code == 200
    assert moved.json()["projectId"] == first_project.json()["id"]

    deleted = await platform_client.delete(f"/api/projects/{project['_id']}")
    assert deleted.status_code == 200
    assert deleted.json()["deletedCount"] == 1


@pytest.mark.asyncio
async def test_project_file_compatibility_contract(platform_client: AsyncClient):
    team = await platform_client.post("/api/teams/", json={"name": "Files Team"})
    project = await platform_client.post("/api/projects/", json={"team_id": team.json()["id"], "name": "Files Project"})
    uploaded = await platform_client.post(
        "/api/files/",
        data={"project_id": str(project.json()["id"])},
        files={"file": ("folder/notes.txt", b"notes", "text/plain")},
    )
    assert uploaded.status_code == 201
    file_id = uploaded.json()["id"]

    listed = await platform_client.get(f"/api/projects/{project.json()['id']}/files")
    assert listed.status_code == 200
    assert listed.json()[0]["file_id"] == str(file_id)

    removed = await platform_client.delete(f"/api/projects/{project.json()['id']}/files/{file_id}")
    assert removed.status_code == 200
    assert removed.json()["fileCount"] == 0

    available = await platform_client.get(f"/api/projects/{project.json()['id']}/files/available")
    assert available.status_code == 200
    assert available.json()["files"][0]["file_id"] == str(file_id)


@pytest.mark.asyncio
async def test_numeric_roles_use_rbac_route_while_named_roles_use_chat_compatibility(platform_client: AsyncClient):
    numeric = await platform_client.get("/api/roles/1")
    assert numeric.status_code == 403

    named = await platform_client.get("/api/roles/USER")
    assert named.status_code == 200
    assert named.json()["name"] == "USER"


@pytest.mark.asyncio
async def test_phase_one_share_search_preset_feedback_and_trace_contracts(platform_client: AsyncClient):
    team = await platform_client.post("/api/teams/", json={"name": "Phase One Extras"})
    project = await platform_client.post("/api/projects/", json={"team_id": team.json()["id"], "name": "Extras Project"})
    conversation = await platform_client.post(
        "/api/conversations/", json={"project_id": project.json()["id"], "title": "Extras Chat"}
    )
    conversation_id = conversation.json()["id"]
    message = await platform_client.post(f"/api/conversations/{conversation_id}/messages", json={"content": "response to rate"})
    message_id = message.json()["message_id"]
    searched = await platform_client.get("/api/convos", params={"search": "response"})
    assert searched.status_code == 200
    assert [item["conversationId"] for item in searched.json()["conversations"]] == [str(conversation_id)]

    preset = await platform_client.post(
        "/api/presets",
        json={"title": "Daily DSH", "endpoint": "dsh", "model": "platform-default", "defaultPreset": True},
    )
    assert preset.status_code == 201
    assert preset.json()["presetId"]
    listed_presets = await platform_client.get("/api/presets")
    assert listed_presets.status_code == 200
    assert listed_presets.json()[0]["title"] == "Daily DSH"

    feedback = await platform_client.put(
        f"/api/messages/{conversation_id}/{message_id}/feedback",
        json={"feedback": {"rating": "thumbsUp", "tag": "accurate_reliable", "text": "clear"}},
    )
    assert feedback.status_code == 200
    assert feedback.json() == {
        "messageId": message_id,
        "conversationId": str(conversation_id),
        "feedback": {"rating": "thumbsUp", "tag": "accurate_reliable", "text": "clear"},
    }

    created_share = await platform_client.post(
        f"/api/share/{conversation_id}", json={"targetMessageId": message_id, "snapshotFiles": False}
    )
    assert created_share.status_code == 201
    share_id = created_share.json()["shareId"]
    shared_messages = await platform_client.get(f"/api/share/{share_id}")
    assert shared_messages.status_code == 200
    assert shared_messages.json()["conversationId"] == str(conversation_id)
    assert shared_messages.json()["messages"][0]["messageId"] == message_id

    share_status = await platform_client.get(f"/api/share/link/{conversation_id}")
    assert share_status.status_code == 200
    assert share_status.json()["shareId"] == share_id

    search_enabled = await platform_client.get("/api/search/enable")
    assert search_enabled.status_code == 200
    assert search_enabled.json() is True

    availability = await platform_client.get(f"/api/traces/{conversation_id}/availability")
    assert availability.status_code == 200
    assert availability.json()["available"] is True


@pytest.mark.asyncio
async def test_native_mcp_server_crud_and_runtime_catalog_contract(platform_client: AsyncClient):
    created = await platform_client.post(
        "/api/mcp/servers",
        json={
            "name": "native-mcp",
            "transport": "http",
            "endpoint": "http://127.0.0.1:9/mcp",
            "config": {"title": "Native MCP", "type": "streamable-http", "url": "http://127.0.0.1:9/mcp"},
        },
    )
    assert created.status_code == 201
    server = created.json()
    assert server["name"] == "native-mcp"

    updated = await platform_client.patch(
        f"/api/mcp/servers/{server['id']}",
        json={"config": {"title": "Updated MCP", "type": "streamable-http", "url": "http://127.0.0.1:9/mcp"}},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "native-mcp"

    listed = await platform_client.get("/api/mcp/servers")
    assert listed.status_code == 200
    assert listed.json()["native-mcp"]["title"] == "Updated MCP"

    tools = await platform_client.get("/api/mcp/tools")
    assert tools.status_code == 200
    assert "servers" in tools.json()

    deleted = await platform_client.delete(f"/api/mcp/servers/{server['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["success"] is True
