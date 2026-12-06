"""Concurrent provider changes must compare revisions across API workers."""

import asyncio


async def test_only_one_editor_can_save_the_same_revision(live):
    owner = await live.signed_in("owner")
    fields = {"name": "relay", "protocol": "anthropic-messages", "base_url": "https://relay.example"}
    made = await owner.post("/api/model-providers", json={**fields, "api_key": "test-only"})
    assert made.status_code == 201
    path = f"/api/model-providers/{made.json()['id']}"
    responses = await asyncio.gather(
        *(owner.put(path, json={**fields, "name": f"edit-{i}", "expected_revision": 1}) for i in range(4))
    )
    assert sorted(r.status_code for r in responses) == [200, 409, 409, 409]
    assert (await owner.get("/api/model-providers")).json()[0]["revision"] == 2
