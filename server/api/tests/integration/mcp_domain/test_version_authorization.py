"""Authorization and version pins through FastAPI with real PostgreSQL and a controlled OAuth issuer."""

import base64
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
from sqlalchemy import select

from src.infrastructure.config.settings import settings
from src.modules.common.resource_selection import ResourcePin
from src.modules.mcp import authorization
from src.modules.mcp.models import McpAuthorization
from src.modules.mcp.resolve import resolve_for_session

BASE = "/api/mcp/servers"


async def test_oauth_cancel_pkce_replay_expiry_and_disconnect(auth_client, test_user, db_session, monkeypatch):
    oauth = {
        "client_id": "nexus-test",
        "authorization_endpoint": "https://issuer.example/authorize",
        "token_endpoint": "https://issuer.example/token",
        "revocation_endpoint": "https://issuer.example/revoke",
    }
    response = await auth_client.post(
        BASE, json={"name": "office", "transport": "http", "url": "https://office.example/mcp", "oauth": oauth}
    )
    assert response.status_code == 201, response.text
    server = response.json()
    uri = f"{BASE}/{server['id']}/versions/{server['version_id']}"
    requests = []
    challenge: str | None = None

    async def issuer(request):
        fields = parse_qs(request.content.decode())
        requests.append(request.url.path)
        if request.url.path == "/revoke":
            assert fields["token"] == ["test-token"]
            return httpx2.Response(200)
        assert fields["code"] == ["accepted"]
        assert fields["resource"] == ["https://office.example/mcp"]
        actual = hashlib.sha256(fields["code_verifier"][0].encode()).digest()
        assert base64.urlsafe_b64encode(actual).decode().rstrip("=") == challenge
        return httpx2.Response(200, json={"access_token": "test-token", "token_type": "Bearer", "expires_in": 600})

    async def public(url):
        assert url == oauth["authorization_endpoint"]

    monkeypatch.setattr(authorization, "public_endpoint", public)
    monkeypatch.setattr(authorization, "guarded_client", lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(issuer)))

    async def start():
        response = await auth_client.post(uri + "/oauth/start")
        assert response.status_code == 200, response.text
        return parse_qs(urlsplit(response.json()["authorization_url"]).query)

    pending = await start()
    assert (await auth_client.get(uri + "/authorization")).json()["state"] == "authorizing"
    assert (
        await auth_client.get(uri + "/oauth/callback", params={"state": pending["state"][0], "error": "access_denied"})
    ).status_code == 303
    assert (await auth_client.get(uri + "/authorization")).json()["state"] == "disconnected"
    pending = await start()
    state = pending["state"][0]
    challenge = pending["code_challenge"][0]
    assert (await auth_client.get(uri + "/oauth/callback", params={"state": "wrong", "code": "accepted"})).status_code == 400
    for expected in [303, 400]:
        response = await auth_client.get(uri + "/oauth/callback", params={"state": state, "code": "accepted"})
        assert response.status_code == expected
    before = await resolve_for_session(db_session, test_user["id"], "codex", settings.SECRET_KEY)
    assert before.mcp_config["office"]["headers"]["Authorization"] == "Bearer test-token"
    status = await auth_client.get(uri + "/authorization")
    assert status.json()["state"] == "connected" and "test-token" not in status.text
    row = await db_session.scalar(select(McpAuthorization))
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    assert (await auth_client.get(uri + "/authorization")).json()["state"] == "expired"
    assert not (await resolve_for_session(db_session, test_user["id"], "codex", settings.SECRET_KEY)).mcp_config

    async def issuer_down(request):
        return httpx2.Response(503)

    monkeypatch.setattr(
        authorization, "guarded_client", lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(issuer_down))
    )
    assert (await auth_client.delete(uri + "/authorization")).status_code == 502
    revoked = (await auth_client.get(uri + "/authorization")).json()
    assert revoked["state"] == "revoked" and revoked["retry_revocation"]
    monkeypatch.setattr(authorization, "guarded_client", lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(issuer)))
    assert (await auth_client.delete(uri + "/authorization")).status_code == 204
    assert (await auth_client.get(uri + "/authorization")).json()["state"] == "revoked"
    assert requests == ["/token", "/revoke"]


async def test_secret_staging_and_pinned_versions(auth_client, test_user, db_session):
    created = (
        await auth_client.post(BASE, json={"name": "office", "transport": "stdio", "command": "python", "args": ["old"]})
    ).json()
    sid, first = created["id"], created["version_id"]
    uri = f"{BASE}/{sid}/versions/{first}"
    result = await auth_client.put(uri + "/credentials", json={"env": {"KEY": "one-time-test-value"}})
    assert result.status_code == 200, result.text
    assert result.json()["has_staged"] and "one-time-test-value" not in result.text

    async def select_version():
        return await resolve_for_session(
            db_session, test_user["id"], "codex", settings.SECRET_KEY, [ResourcePin(resource_id=sid, version_id=first)]
        )

    assert "env" not in (await select_version()).mcp_config["office"]
    await auth_client.post(uri + "/credentials/activate")
    selected = await select_version()
    assert selected.mcp_config["office"]["env"] == {"KEY": "one-time-test-value"}
    updated = await auth_client.patch(f"{BASE}/{sid}", json={"args": ["new"]})
    assert updated.json()["version_id"] != first
    assert (await select_version()).mcp_config["office"]["args"] == ["old"]
    assert (await resolve_for_session(db_session, test_user["id"], "codex", settings.SECRET_KEY)).mcp_config["office"] == {
        "command": "python",
        "args": ["new"],
    }
    assert (await auth_client.delete(uri + "/authorization")).status_code == 204
    assert not await authorization.grants_available(db_session, test_user["id"], selected.injected)


async def test_stdio_tools_are_discovered_in_disposable_sandbox(auth_client):
    script = Path(__file__).resolve().parents[5] / "web/e2e/fixtures/invoice-mcp.py"
    body = {"name": "invoice", "command": "python", "args": ["-c", script.read_text()], "transport": "stdio"}
    created = (await auth_client.post(BASE, json=body)).json()
    response = await auth_client.post(f"{BASE}/{created['id']}/test", json={"timeout": 30})
    assert response.status_code == 200
    assert response.json() == {"ok": True, "tools": ["invoice_total"]}
    status = (await auth_client.get(f"{BASE}/{created['id']}/versions/{created['version_id']}/authorization")).json()
    assert status["discovery"]["tools"] == ["invoice_total"]
    assert status["discovery"]["duration_ms"] > 0 and status["discovery"]["image"]
