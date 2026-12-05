"""Provider connections changed and deleted through the full route layer, each account's own, on two real workers."""

from pathlib import Path

import httpx

from src.modules.model.personal import user_dir

PATH = "/api/llm/provider-connections"
KEY = "sk-conn-0123456789abcdef"
ROTATED_KEY = "sk-conn-rotated-fedcba9876543210"


async def _make(client: httpx.AsyncClient, name: str = "mine") -> dict:
    made = await client.post(PATH, json={"display_name": name, "api_key": KEY})
    assert made.status_code == 201, made.text[:300]

    return dict(made.json())


async def _listed(client: httpx.AsyncClient) -> list[dict]:
    listed = await client.get(PATH)
    assert listed.status_code == 200, listed.text[:300]

    return list(listed.json())


def _files_holding(root: Path, text: str) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file() and text.encode() in path.read_bytes()]


async def test_a_patch_changes_what_it_names_and_never_shows_a_key(live):
    owner = await live.signed_in("owner")
    connection = await _make(owner)

    renamed = await owner.patch(f"{PATH}/{connection['id']}", json={"display_name": "renamed"})

    assert renamed.status_code == 200, renamed.text[:300]
    assert renamed.json()["display_name"] == "renamed"
    assert renamed.json()["api_key_set"] is True
    assert KEY not in renamed.text
    assert [(item["display_name"], item["api_key_set"]) for item in await _listed(owner)] == [("renamed", True)]


async def test_a_patch_that_names_nothing_or_clears_the_key_is_refused_and_changes_nothing(live):
    owner = await live.signed_in("owner")
    connection = await _make(owner)
    target = f"{PATH}/{connection['id']}"

    empty = await owner.patch(target, json={})
    cleared = await owner.patch(target, json={"api_key": None})

    assert empty.status_code == 422, empty.text[:300]
    assert cleared.status_code == 422, cleared.text[:300]
    assert [(item["display_name"], item["api_key_set"]) for item in await _listed(owner)] == [("mine", True)]


async def test_a_rotated_key_replaces_the_old_one_on_disk_and_neither_is_written_in_the_clear(live, tmp_path):
    owner = await live.signed_in("owner")
    connection = await _make(owner)
    directory = user_dir(str(tmp_path / "data"), live.users["owner"])

    rotated = await owner.patch(f"{PATH}/{connection['id']}", json={"api_key": ROTATED_KEY})

    assert rotated.status_code == 200, rotated.text[:300]
    assert rotated.json()["api_key_set"] is True
    assert ROTATED_KEY not in rotated.text
    assert KEY not in rotated.text
    assert any(directory.rglob("*.json"))
    assert _files_holding(directory, KEY) == []
    assert _files_holding(directory, ROTATED_KEY) == []


async def test_another_account_cannot_change_or_delete_it_and_it_stays_intact(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    connection = await _make(owner)
    target = f"{PATH}/{connection['id']}"

    patched = await stranger.patch(target, json={"display_name": "hijacked"})
    rotated = await stranger.patch(target, json={"api_key": ROTATED_KEY})
    deleted = await stranger.delete(target)

    assert (patched.status_code, rotated.status_code, deleted.status_code) == (404, 404, 404)
    assert [(item["display_name"], item["api_key_set"]) for item in await _listed(owner)] == [("mine", True)]
    assert await _listed(stranger) == []


async def test_a_delete_returns_the_connection_without_a_key_and_a_second_one_is_404(live):
    owner = await live.signed_in("owner")
    connection = await _make(owner)
    target = f"{PATH}/{connection['id']}"

    deleted = await owner.delete(target)

    assert deleted.status_code == 200, deleted.text[:300]
    assert deleted.json()["id"] == connection["id"]
    assert deleted.json()["api_key_set"] is False
    assert KEY not in deleted.text
    assert await _listed(owner) == []
    assert (await owner.delete(target)).status_code == 404
    assert (await owner.patch(target, json={"display_name": "late"})).status_code == 404


async def test_an_id_that_was_never_made_is_404(live):
    owner = await live.signed_in("owner")

    assert (await owner.patch(f"{PATH}/{'0' * 32}", json={"display_name": "x"})).status_code == 404
    assert (await owner.delete(f"{PATH}/{'0' * 32}")).status_code == 404
