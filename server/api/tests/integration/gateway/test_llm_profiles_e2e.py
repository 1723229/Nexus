"""LLM profiles saved, read, renamed, activated and deleted through the full route layer, each account's own."""

from pathlib import Path

import httpx

from src.modules.model.personal import user_dir

PATH = "/api/profiles"
KEY = "sk-profile-0123456789abcdef-owner"


def _body(model: str = "test/model") -> dict:
    return {"llm": {"model": model, "api_key": KEY}, "include_secrets": True}


async def _names(client: httpx.AsyncClient) -> list[str]:
    listed = await client.get(PATH)
    assert listed.status_code == 200, listed.text[:300]
    body = listed.json()
    items = body.get("profiles", body) if isinstance(body, dict) else body

    return sorted(str(item["name"]) if isinstance(item, dict) else str(item) for item in items)


def _files_holding(root: Path, text: str) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file() and text.encode() in path.read_bytes()]


async def test_a_saved_profile_is_the_accounts_own_and_not_written_in_the_clear(live, tmp_path):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")

    saved = await owner.post(f"{PATH}/mine", json=_body())

    assert saved.status_code == 201, saved.text[:300]
    assert KEY not in saved.text
    assert await _names(owner) == ["mine"]
    assert await _names(stranger) == []
    assert (await stranger.get(f"{PATH}/mine")).status_code == 404
    assert KEY not in (await owner.get(f"{PATH}/mine")).text
    directory = user_dir(str(tmp_path / "data"), live.users["owner"])
    assert any(directory.rglob("*.json"))
    assert _files_holding(directory, KEY) == []
    assert not (user_dir(str(tmp_path / "data"), live.users["stranger"]) / "profiles").exists() or not any(
        user_dir(str(tmp_path / "data"), live.users["stranger"]).rglob("mine*")
    )


async def test_the_same_name_in_two_accounts_is_two_profiles(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")

    assert (await owner.post(f"{PATH}/shared", json=_body("owner/model"))).status_code == 201
    assert (await stranger.post(f"{PATH}/shared", json=_body("stranger/model"))).status_code == 201

    assert await _names(owner) == ["shared"]
    assert await _names(stranger) == ["shared"]
    assert "owner/model" in (await owner.get(f"{PATH}/shared")).text
    assert "stranger/model" in (await stranger.get(f"{PATH}/shared")).text
    assert "stranger/model" not in (await owner.get(f"{PATH}/shared")).text


async def test_another_account_cannot_rename_or_activate_it_and_its_delete_leaves_it_in_place(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    assert (await owner.post(f"{PATH}/mine", json=_body())).status_code == 201

    renamed = await stranger.post(f"{PATH}/mine/rename", json={"new_name": "taken"})
    activated = await stranger.post(f"{PATH}/mine/activate")
    deleted = await stranger.delete(f"{PATH}/mine")

    assert renamed.status_code == 404, renamed.text[:200]
    assert activated.status_code == 404, activated.text[:200]
    # the engine's delete is idempotent: it answers 200 for a name this account does not have, and removes nothing
    assert deleted.status_code == 200, deleted.text[:200]
    assert await _names(owner) == ["mine"]
    assert await _names(stranger) == []


async def test_activating_applies_only_to_the_accounts_own_settings(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    assert (await owner.post(f"{PATH}/mine", json=_body("owner/model"))).status_code == 201

    activated = await owner.post(f"{PATH}/mine/activate")

    assert activated.status_code == 200, activated.text[:300]
    assert (await owner.get("/api/settings")).json()["active_profile"] == "mine"
    assert (await stranger.get("/api/settings")).json()["active_profile"] is None


async def test_rename_and_delete_of_the_owners_own_profile_work_and_leave_the_other_account_alone(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    assert (await owner.post(f"{PATH}/mine", json=_body())).status_code == 201
    assert (await stranger.post(f"{PATH}/theirs", json=_body())).status_code == 201

    renamed = await owner.post(f"{PATH}/mine/rename", json={"new_name": "renamed"})
    assert renamed.status_code == 200, renamed.text[:300]
    assert await _names(owner) == ["renamed"]

    deleted = await owner.delete(f"{PATH}/renamed")
    assert deleted.status_code == 200, deleted.text[:300]
    assert await _names(owner) == []
    assert await _names(stranger) == ["theirs"]
