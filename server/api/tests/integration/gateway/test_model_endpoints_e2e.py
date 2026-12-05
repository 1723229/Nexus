"""The administrator's model endpoints through the full route layer, on two real workers and a real login."""

import httpx
import pytest
from sqlalchemy import select

from src.modules.model.defaults import default_credential
from src.modules.model.models import ModelEndpoint
from src.modules.model.sealing import mask, unseal

MASTER = "gateway-e2e-secret-key-of-at-least-32-bytes"
KEY = "sk-admin-0123456789abcdef"
OTHER_KEY = "sk-admin-other-fedcba9876543210"
PATH = "/api/model-endpoints"


def _body(name: str = "main", agent_kind: str = "claude-code", **more) -> dict:
    return {"agent_kind": agent_kind, "name": name, "api_key": KEY, **more}


async def _rows(live) -> list[ModelEndpoint]:
    async with live.sessions() as db:
        return list((await db.execute(select(ModelEndpoint).order_by(ModelEndpoint.id))).scalars())


async def _defaults(admin: httpx.AsyncClient, agent_kind: str) -> list[str]:
    listed = await admin.get(PATH)
    assert listed.status_code == 200, listed.text[:300]

    return [item["name"] for item in listed.json() if item["agent_kind"] == agent_kind and item["is_default"]]


async def test_somebody_signed_out_reaches_none_of_it(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        assert (await anonymous.get(PATH)).status_code == 401
        assert (await anonymous.post(PATH, json=_body())).status_code == 401
        assert (await anonymous.patch(f"{PATH}/1", json={"enabled": False})).status_code == 401
        assert (await anonymous.delete(f"{PATH}/1")).status_code == 401


async def test_an_ordinary_account_is_refused_and_nothing_is_written(live):
    member = await live.signed_in("member")

    assert (await member.get(PATH)).status_code == 403
    assert (await member.post(PATH, json=_body())).status_code == 403
    assert (await member.patch(f"{PATH}/1", json={"enabled": False})).status_code == 403
    assert (await member.delete(f"{PATH}/1")).status_code == 403
    assert await _rows(live) == []


async def test_the_key_is_stored_sealed_and_never_comes_back(live):
    admin = await live.signed_in("admin", superuser=True)

    made = await admin.post(PATH, json=_body())

    assert made.status_code == 201, made.text[:300]
    assert made.json()["api_key_masked"] == mask(KEY)
    assert "api_key" not in made.json()
    assert KEY not in made.text
    assert KEY not in (await admin.get(PATH)).text
    (row,) = await _rows(live)
    assert KEY not in row.api_key_ciphertext
    assert unseal(MASTER, row.api_key_ciphertext) == KEY
    assert row.created_by == live.users["admin"]


async def test_the_default_is_what_a_conversation_resolves(live):
    admin = await live.signed_in("admin", superuser=True)

    made = await admin.post(
        PATH,
        json=_body(base_url="https://models.example.com/anthropic", default_model="model-1", is_default=True),
    )

    assert made.status_code == 201, made.text[:300]
    async with live.sessions() as db:
        found = await default_credential(db, "claude-code", MASTER)
        other = await default_credential(db, "codex", MASTER)
    assert found is not None
    assert (found.api_key, found.base_url, found.model) == (KEY, "https://models.example.com/anthropic", "model-1")
    assert other is None


async def test_a_name_is_held_once_whatever_the_adapter(live):
    admin = await live.signed_in("admin", superuser=True)
    assert (await admin.post(PATH, json=_body("main"))).status_code == 201

    same_kind = await admin.post(PATH, json=_body("main"))
    other_kind = await admin.post(PATH, json=_body("main", agent_kind="codex"))

    assert same_kind.status_code == 409, same_kind.text[:300]
    assert other_kind.status_code == 409, other_kind.text[:300]
    assert len(await _rows(live)) == 1


async def test_making_one_the_default_unmakes_the_previous_one_of_that_adapter_only(live):
    admin = await live.signed_in("admin", superuser=True)
    first = (await admin.post(PATH, json=_body("first", is_default=True))).json()
    assert (await admin.post(PATH, json=_body("second", is_default=True))).status_code == 201
    assert (await admin.post(PATH, json=_body("codex-one", agent_kind="codex", is_default=True))).status_code == 201

    assert await _defaults(admin, "claude-code") == ["second"]
    assert await _defaults(admin, "codex") == ["codex-one"]

    moved = await admin.patch(f"{PATH}/{first['id']}", json={"is_default": True})
    assert moved.status_code == 200, moved.text[:300]
    assert await _defaults(admin, "claude-code") == ["first"]
    assert await _defaults(admin, "codex") == ["codex-one"]

    cleared = await admin.patch(f"{PATH}/{first['id']}", json={"is_default": False})
    assert cleared.status_code == 200, cleared.text[:300]
    assert await _defaults(admin, "claude-code") == []


async def test_a_patch_changes_what_it_names_and_keeps_the_rest(live):
    admin = await live.signed_in("admin", superuser=True)
    made = await admin.post(
        PATH, json=_body(base_url="https://models.example.com/v1", default_model="model-1", models=["model-1"])
    )
    target = f"{PATH}/{made.json()['id']}"

    renamed = await admin.patch(target, json={"name": "renamed"})

    assert renamed.status_code == 200, renamed.text[:300]
    assert renamed.json()["name"] == "renamed"
    assert renamed.json()["base_url"] == "https://models.example.com/v1"
    assert renamed.json()["default_model"] == "model-1"
    assert renamed.json()["models"] == ["model-1"]
    (row,) = await _rows(live)
    assert unseal(MASTER, row.api_key_ciphertext) == KEY

    echoed = await admin.patch(target, json={"api_key": mask(KEY)})
    assert echoed.status_code == 200, echoed.text[:300]
    (row,) = await _rows(live)
    assert unseal(MASTER, row.api_key_ciphertext) == KEY

    replaced = await admin.patch(target, json={"api_key": OTHER_KEY})
    assert replaced.status_code == 200, replaced.text[:300]
    assert replaced.json()["api_key_masked"] == mask(OTHER_KEY)
    assert OTHER_KEY not in replaced.text
    (row,) = await _rows(live)
    assert unseal(MASTER, row.api_key_ciphertext) == OTHER_KEY

    cleared = await admin.patch(target, json={"default_model": None})
    assert cleared.status_code == 200, cleared.text[:300]
    assert cleared.json()["default_model"] is None


@pytest.mark.parametrize(
    "change",
    [{"api_key": None}, {"name": None}, {"base_url": "ftp://models.example.com"}, {"base_url": "http://user:pw@h.example"}],
)
async def test_a_patch_that_cannot_hold_is_refused_and_changes_nothing(live, change):
    admin = await live.signed_in("admin", superuser=True)
    made = await admin.post(PATH, json=_body())

    refused = await admin.patch(f"{PATH}/{made.json()['id']}", json=change)

    assert refused.status_code == 422, refused.text[:300]
    (row,) = await _rows(live)
    assert (row.name, unseal(MASTER, row.api_key_ciphertext)) == ("main", KEY)


@pytest.mark.parametrize(
    "body",
    [
        _body(agent_kind="gemini-cli"),
        _body(base_url="http://user:pw@h.example"),
        _body(base_url="file:///etc/passwd"),
        {**_body(), "api_key": ""},
        _body(name="nul\x00name"),
    ],
)
async def test_a_body_that_cannot_hold_is_refused_and_writes_nothing(live, body):
    admin = await live.signed_in("admin", superuser=True)

    refused = await admin.post(PATH, json=body)

    assert refused.status_code == 422, refused.text[:300]
    assert await _rows(live) == []


async def test_an_endpoint_that_is_not_there_is_404_and_a_deleted_one_goes(live):
    admin = await live.signed_in("admin", superuser=True)

    assert (await admin.patch(f"{PATH}/999", json={"enabled": False})).status_code == 404
    assert (await admin.delete(f"{PATH}/999")).status_code == 404
    made = await admin.post(PATH, json=_body())
    target = f"{PATH}/{made.json()['id']}"

    assert (await admin.delete(target)).status_code == 204
    assert (await admin.delete(target)).status_code == 404
    assert await _rows(live) == []
