"""Personal model provider updates, credential rotation and revocation through two API workers."""

from typing import Any, cast

import httpx

from src.modules.model.models import ModelProvider
from src.modules.model.sealing import unseal
from tests.integration.gateway.conftest import SECRET

PATH = "/api/model-providers"
FIELDS = {"name": "mine", "protocol": "anthropic-messages", "base_url": "https://models.example"}
KEY = "test-provider-original"
ROTATED_KEY = "test-provider-rotated"


async def _make(client: httpx.AsyncClient) -> dict:
    made = await client.post(PATH, json={**FIELDS, "scope": "personal", "api_key": KEY})
    assert made.status_code == 201
    assert KEY not in made.text
    return cast(dict[str, Any], made.json())


async def _listed(client: httpx.AsyncClient) -> list[dict]:
    listed = await client.get(PATH)
    assert listed.status_code == 200
    return cast(list[dict], listed.json())


async def test_an_update_changes_the_name_and_never_shows_a_key(live):
    owner = await live.signed_in("owner")
    connection = await _make(owner)
    renamed = await owner.put(
        f"{PATH}/{connection['id']}", json={**FIELDS, "name": "renamed", "expected_revision": connection["revision"]}
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "renamed"
    assert renamed.json()["has_api_key"] is True
    assert renamed.json()["revision"] == connection["revision"] + 1
    assert KEY not in renamed.text
    assert await _listed(owner) == [renamed.json()]


async def test_an_empty_update_or_an_endpoint_change_without_a_credential_is_refused(live):
    owner = await live.signed_in("owner")
    connection = await _make(owner)
    target = f"{PATH}/{connection['id']}"
    assert (await owner.put(target, json={})).status_code == 422
    changed = {**FIELDS, "base_url": "https://another.example", "expected_revision": connection["revision"]}
    assert (await owner.put(target, json=changed)).status_code == 422
    assert await _listed(owner) == [connection]


async def test_rotation_replaces_the_sealed_key_in_the_database(live):
    owner = await live.signed_in("owner")
    connection = await _make(owner)

    async def stored_key():
        async with live.sessions() as db:
            row = await db.get(ModelProvider, connection["id"])
            assert row is not None
            return row.api_key_ciphertext

    original = await stored_key()
    rotated = await owner.put(
        f"{PATH}/{connection['id']}", json={**FIELDS, "api_key": ROTATED_KEY, "expected_revision": connection["revision"]}
    )
    assert rotated.status_code == 200
    assert rotated.json()["has_api_key"] is True
    current = await stored_key()
    assert original != current
    for plaintext in (KEY, ROTATED_KEY):
        assert plaintext not in rotated.text and plaintext not in original and plaintext not in current
    assert unseal(SECRET, original) == KEY
    assert unseal(SECRET, current) == ROTATED_KEY


async def test_another_account_cannot_change_or_delete_the_provider(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    connection = await _make(owner)
    target = f"{PATH}/{connection['id']}"
    version = {"expected_revision": connection["revision"]}
    assert (await stranger.put(target, json={**FIELDS, "name": "renamed", **version})).status_code == 404
    assert (await stranger.put(target, json={**FIELDS, "api_key": ROTATED_KEY, **version})).status_code == 404
    assert (await stranger.delete(target, params=version)).status_code == 404
    assert await _listed(owner) == [connection]
    assert await _listed(stranger) == []


async def test_deleting_a_provider_erases_its_credential_and_removes_its_resource(live):
    owner = await live.signed_in("owner")
    connection = await _make(owner)
    target = f"{PATH}/{connection['id']}"
    version = {"expected_revision": connection["revision"]}
    deleted = await owner.delete(target, params=version)
    assert deleted.status_code == 204 and not deleted.content
    assert await _listed(owner) == []
    assert (await owner.delete(target, params=version)).status_code == 404
    assert (await owner.put(target, json={**FIELDS, **version})).status_code == 404
    async with live.sessions() as db:
        row = await db.get(ModelProvider, connection["id"])
        assert row is not None and row.revoked and row.api_key_ciphertext == ""


async def test_an_id_that_was_never_made_is_404(live):
    owner = await live.signed_in("owner")
    target = f"{PATH}/12345"
    version = {"expected_revision": 1}
    assert (await owner.put(target, json={**FIELDS, **version})).status_code == 404
    assert (await owner.delete(target, params=version)).status_code == 404
