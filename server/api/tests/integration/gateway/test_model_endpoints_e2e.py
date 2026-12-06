"""Provider credentials and ownership through the real authentication gateway."""

from src.modules.model.models import ModelProvider
from src.modules.model.sealing import unseal

MASTER = "gateway-e2e-secret-key-of-at-least-32-bytes"


async def test_personal_provider_is_sealed_and_visible_only_to_owner(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    payload = {
        "scope": "personal",
        "name": "relay",
        "protocol": "anthropic-messages",
        "base_url": "https://models.example/v1",
        "api_key": "test-provider-key",
    }
    response = await owner.post("/api/model-providers", json=payload)
    assert response.status_code == 201, response.text
    item = response.json()
    assert payload["api_key"] not in response.text
    assert (await stranger.get("/api/model-providers")).json() == []
    assert (await stranger.delete(f"/api/model-providers/{item['id']}?expected_revision=1")).status_code == 404
    async with live.sessions() as db:
        row = await db.get(ModelProvider, item["id"])
        assert unseal(MASTER, row.api_key_ciphertext) == payload["api_key"]
    assert (await owner.delete(f"/api/model-providers/{item['id']}?expected_revision=1")).status_code == 204
    assert (await owner.get("/api/model-providers")).json() == []
