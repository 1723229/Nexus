"""The scoped routing API, its authorization, credential invalidation, and immutable execution pins."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from sqlalchemy import select

from src.modules.conversation.models import Conversation
from src.modules.model import probe
from src.modules.model import routes as endpoints
from src.modules.model.models import ModelProvider
from src.modules.model.routing import choose, pin_available


async def test_effective_route_exposes_only_the_active_models_reported_effort(superuser_auth_client, monkeypatch):
    client = superuser_auth_client
    reported = {
        "current_effort": "medium",
        "available_efforts": [
            {"value": "none", "name": "None"},
            {"value": "medium", "name": "Medium"},
        ],
    }
    monkeypatch.setattr(probe, "probe", AsyncMock(return_value=reported))
    _, route_id = await add_route(client, "global", "verified-model")
    path = f"/api/model-routes/{route_id}"
    assert (await client.post(path + "/probe", json={"expected_revision": 1})).status_code == 200
    activate = {"expected_revision": 1, "expected_policy_revision": 1}
    assert (await client.post(path + "/activate", json=activate)).status_code == 200
    effective = await client.get("/api/model-routes/effective")
    assert effective.json() == {"source": "global", "model": "verified-model", "effort": reported}
    refused = await client.post("/api/conversations", json={"acp_effort": "high"})
    assert refused.status_code == 422
    assert refused.json()["code"] == "reasoning_effort_unavailable"


async def add_route(client, scope, name, protocol="anthropic-messages"):
    provider = await client.post(
        "/api/model-providers",
        json={
            "scope": scope,
            "name": name,
            "protocol": protocol,
            "base_url": "https://models.example/v1",
            "api_key": "test-only-secret",
        },
    )
    assert provider.status_code == 201, provider.text
    assert "test-only-secret" not in provider.text
    provider_id = provider.json()["id"]
    response = await client.post("/api/model-routes", json={"provider_id": provider_id, "model": name})
    assert response.status_code == 201, response.text
    return provider_id, response.json()["id"]


async def test_ordinary_account_cannot_inspect_or_alter_global_configuration(auth_client):
    assert (await auth_client.get("/api/model-routes")).json()["protocols"] == ["anthropic-messages"]
    body = {
        "scope": "personal",
        "name": "wrong protocol",
        "protocol": "openai-responses",
        "base_url": "",
        "api_key": "test-key",
    }
    assert (await auth_client.post("/api/model-providers", json=body)).status_code == 409
    assert (await auth_client.post("/api/executors/rescan")).status_code == 403
    for path in (
        "/api/executors",
        "/api/execution-policy",
        "/api/model-routes?scope=global",
        "/api/model-providers?scope=global",
    ):
        assert (await auth_client.get(path)).status_code == 403
    assert (
        await auth_client.put("/api/execution-policy", json={"executor_id": "codex", "expected_revision": 1})
    ).status_code == 403
    assert (await auth_client.post("/api/conversations", json={"tags": {"acpserver": "codex"}})).status_code == 422
    for path in ("/api/profiles", "/api/agent-profiles", "/api/provider-connections", "/api/settings/secrets"):
        assert (await auth_client.get(path)).status_code == 404


async def test_access_is_scoped_and_old_activation_cannot_replace_newer_state(
    superuser_auth_client, test_superuser, db_session, monkeypatch
):
    client = superuser_auth_client
    checked = AsyncMock(return_value=None)
    monkeypatch.setattr(probe, "probe", checked)
    global_provider, global_route = await add_route(client, "global", "platform")
    own_provider, own_route = await add_route(client, "personal", "private")
    user_id = test_superuser["id"]
    assert (await client.get("/api/model-routes/effective")).json() == {"source": "none", "model": None}
    for route_id in (global_route, own_route):
        path = f"/api/model-routes/{route_id}"
        activate = {"expected_revision": 1, "expected_policy_revision": 1}
        assert (await client.post(path + "/activate", json=activate)).status_code == 409
        assert (await client.post(path + "/probe", json={"expected_revision": 1})).status_code == 200
        assert (await client.post(path + "/activate", json=activate)).status_code == 200
        assert (await client.post(path + "/activate", json=activate)).status_code == 409
    assert checked.await_count == 2
    assert (await client.get("/api/model-routes/effective")).json() == {"source": "personal", "model": "private"}
    selected = await choose(db_session, user_id)
    assert selected is not None
    conversation = Conversation(id=str(uuid4()), owner_id=user_id, execution_snapshot=selected.snapshot())
    db_session.add(conversation)
    await db_session.commit()
    assert await pin_available(db_session, conversation.id)
    saved = await db_session.scalar(select(ModelProvider).where(ModelProvider.id == own_provider))
    assert "test-only-secret" not in saved.api_key_ciphertext
    assert (await client.delete(f"/api/model-providers/{own_provider}?expected_revision=1")).status_code == 409
    assert (
        await client.post(
            f"/api/model-routes/{own_route}/deactivate", json={"expected_revision": 1, "expected_policy_revision": 2}
        )
    ).status_code == 204
    assert (await client.delete(f"/api/model-providers/{own_provider}?expected_revision=1")).status_code == 204
    assert not await pin_available(db_session, conversation.id)
    assert (await client.get("/api/model-routes/effective")).json() == {"source": "global", "model": "platform"}
    selected = await choose(db_session, user_id)
    assert selected is not None and selected.provider.id == global_provider


async def test_unverified_switch_preserves_active_route(superuser_auth_client, monkeypatch):
    client = superuser_auth_client
    monkeypatch.setattr(probe, "probe", AsyncMock(return_value=None))
    _, original = await add_route(client, "global", "one")
    _, replacement = await add_route(client, "global", "two", "openai-responses")
    assert (await client.post(f"/api/model-routes/{original}/probe", json={"expected_revision": 1})).status_code == 200
    assert (
        await client.post(
            f"/api/model-routes/{original}/activate", json={"expected_revision": 1, "expected_policy_revision": 1}
        )
    ).status_code == 200
    change = {"executor_id": "codex", "route_id": replacement, "expected_revision": 2}
    assert (await client.put("/api/execution-policy", json=change)).status_code == 409
    assert (await client.get("/api/model-routes/effective")).json()["model"] == "one"
    assert (await client.post(f"/api/model-routes/{replacement}/probe", json={"expected_revision": 1})).status_code == 200
    assert (await client.put("/api/execution-policy", json=change)).status_code == 200
    assert (await client.get("/api/model-routes/effective")).json()["model"] == "two"


async def test_administrator_lists_and_rescans_the_default_image(superuser_auth_client, monkeypatch):

    captured = []

    async def scan(image, specs, *, refresh):
        captured.append((image, refresh))
        return {
            name: {
                "installed": name == "codex",
                "cli_version": "1.2" if name == "codex" else None,
                "adapter_version": None,
                "image_digest": "sha256:abc",
                "scanned_at": "2026-12-05T00:00:00Z",
            }
            for name in specs
        }

    monkeypatch.setattr(endpoints, "get_driver", lambda: SimpleNamespace(scan_adapters=scan))
    first = await superuser_auth_client.get("/api/executors")
    second = await superuser_auth_client.post("/api/executors/rescan")
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert {item["id"]: item["installed"] for item in first.json()} == {"claude-code": False, "codex": True}
    assert [refresh for _, refresh in captured] == [False, True]
