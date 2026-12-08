"""Revoked drafts are not selected, even though their persisted history is still readable."""

from uuid import uuid4

import pytest

from tests.integration.gateway.conftest import SECRET
from tests.model_routing import seed_selection


@pytest.mark.parametrize("resource", ["provider", "route"])
@pytest.mark.parametrize("stopped", [False, True])
async def test_new_chat_skips_a_real_draft_with_a_revoked_pin(live, resource, stopped):
    owner = await live.signed_in("owner")
    async with live.sessions() as db:
        chosen = await seed_selection(db, live.users["owner"], SECRET)
        reference = chosen.route if resource == "route" else chosen.provider
        resource_path = f"/api/model-{resource}s/{reference.id}?expected_revision={reference.revision}"
        deactivate = f"/api/model-routes/{chosen.route.id}/deactivate"
        revision = {"expected_revision": chosen.route.revision, "expected_policy_revision": 1}
    identifier = str(uuid4())
    endpoint = f"/api/conversations/{identifier}"
    made = await owner.post("/api/conversations", json={"conversation_id": identifier}, timeout=120)
    assert made.status_code == 201
    if stopped:
        assert (await owner.post(f"{endpoint}/runtime/stop")).status_code == 204
    assert (await owner.get("/api/conversations/draft")).json() == {"id": identifier}

    # A live default is protected from deletion. Releasing the default alone
    # must not revoke the conversation's original, still valid grant.
    assert (await owner.delete(resource_path)).status_code == 409
    assert (await owner.post(deactivate, json=revision)).status_code == 204
    assert (await owner.get("/api/conversations/draft")).json() == {"id": identifier}
    assert (await owner.delete(resource_path)).status_code == 204
    draft = await owner.get("/api/conversations/draft")
    assert draft.status_code == 200 and draft.json() == {"id": None}
    assert (await owner.get(f"{endpoint}/history")).status_code == 200
    if stopped:
        assert (await owner.get(f"{endpoint}/events/count")).status_code == 503


async def test_new_chat_skips_a_draft_after_its_actual_tool_grant_is_revoked(live):
    owner = await live.signed_in("owner")
    async with live.sessions() as db:
        await seed_selection(db, live.users["owner"], SECRET)
    added = await owner.post(
        "/api/mcp/servers",
        json={
            "name": "draft-qa",
            "transport": "stdio",
            "command": "python",
            "args": ["-c", "from mcp.server.fastmcp import FastMCP; FastMCP('draft-qa').run(transport='stdio')"],
        },
    )
    assert added.status_code == 201
    server_id = added.json()["id"]
    versions = await owner.get(f"/api/mcp/servers/{server_id}/versions")
    assert versions.status_code == 200
    [version] = versions.json()
    base = f"/api/mcp/servers/{server_id}/versions/{version['id']}"
    assert (await owner.put(f"{base}/credentials", json={"env": {"QA_SCOPE": "draft-test"}})).status_code == 200
    assert (await owner.post(f"{base}/credentials/activate")).status_code == 200

    identifier = str(uuid4())
    made = await owner.post(
        "/api/conversations",
        json={
            "conversation_id": identifier,
            "mcp_selections": [{"resource_id": server_id, "version_id": version["id"]}],
        },
        timeout=120,
    )
    assert made.status_code == 201
    endpoint = f"/api/conversations/{identifier}"
    resources = await owner.get(f"{endpoint}/resources")
    assert resources.status_code == 200 and resources.json()["mcp"][0]["version_id"] == version["id"]
    assert (await owner.get("/api/conversations/draft")).json() == {"id": identifier}
    assert (await owner.delete(f"{base}/authorization")).status_code == 204
    assert (await owner.get("/api/conversations/draft")).json() == {"id": None}
    assert (await owner.get(f"{endpoint}/history")).status_code == 200
