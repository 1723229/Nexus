"""The MCP server registry through the full route layer, on two real workers and a real login."""

import httpx
from sqlalchemy import func, select, update

from src.modules.mcp.models import McpBinding, McpServer
from src.modules.user.models import User

SECRET = "sk-live-e2e-secret-value-123"
HEADER_SECRET = "Bearer sk-live-e2e-header-value-456"
MASK = "*" * 10
PATH = "/api/mcp/servers"


def _stdio(**change: object) -> dict[str, object]:
    return {
        "name": "files",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "server"],
        "env": {"TOKEN": SECRET},
        **change,
    }


def _remote(**change: object) -> dict[str, object]:
    return {
        "name": "search",
        "transport": "http",
        "url": "https://mcp.example.com/api",
        "headers": {"Authorization": HEADER_SECRET},
        **change,
    }


async def _count(live, model) -> int:
    async with live.sessions() as db:
        return int((await db.execute(select(func.count()).select_from(model))).scalar_one())


async def test_somebody_signed_out_reaches_none_of_it(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        answers = [
            await anonymous.get(PATH),
            await anonymous.post(PATH, json=_stdio()),
            await anonymous.get(f"{PATH}/1"),
            await anonymous.patch(f"{PATH}/1", json={"description": "x"}),
            await anonymous.delete(f"{PATH}/1"),
            await anonymous.post(f"{PATH}/1/bindings", json={"scope": "user"}),
            await anonymous.patch("/api/mcp/servers/bindings/1", json={"enabled": False}),
            await anonymous.delete("/api/mcp/servers/bindings/1"),
            await anonymous.post(f"{PATH}/1/test"),
        ]

    assert [answer.status_code for answer in answers] == [401] * len(answers)


async def test_a_created_server_shows_names_and_never_values(live):
    owner = await live.signed_in("owner")

    made = await owner.post(PATH, json=_stdio())
    listed = await owner.get(PATH)
    read = await owner.get(f"{PATH}/{made.json()['id']}")

    assert made.status_code == 201, made.text[:300]
    for answer in (made, listed, read):
        assert SECRET not in answer.text
    assert made.json()["secrets"] == {"env": {"TOKEN": MASK}}
    assert [item["id"] for item in listed.json()] == [made.json()["id"]]
    assert read.json()["bindings"][0]["scope"] == "user"
    async with live.sessions() as db:
        sealed = (await db.execute(select(McpServer.secrets_ciphertext))).scalar_one()
    assert sealed is not None and SECRET not in sealed


async def test_two_workers_answer_the_same_list(live):
    owner = await live.signed_in("owner")
    await owner.post(PATH, json=_stdio())

    answers = [await owner.get(PATH) for _ in range(12)]

    assert {answer.status_code for answer in answers} == {200}
    assert len({tuple(item["id"] for item in answer.json()) for answer in answers}) == 1


async def test_somebody_elses_own_scope_server_is_neither_listed_nor_readable(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    made = (await owner.post(PATH, json=_stdio())).json()

    assert (await stranger.get(PATH)).json() == []
    for answer in (
        await stranger.get(f"{PATH}/{made['id']}"),
        await stranger.patch(f"{PATH}/{made['id']}", json={"description": "x"}),
        await stranger.delete(f"{PATH}/{made['id']}"),
        await stranger.post(f"{PATH}/{made['id']}/test"),
    ):
        assert answer.status_code == 404


async def test_a_global_server_is_for_an_administrator_to_make(live):
    admin = await live.signed_in("admin", superuser=True)
    ordinary = await live.signed_in("ordinary")

    refused = await ordinary.post(PATH, json=_stdio(scope="global"))
    made = await admin.post(PATH, json=_stdio(scope="global"))

    assert refused.status_code == 403
    assert await _count(live, McpServer) == 1
    assert made.status_code == 201, made.text[:300]
    assert [item["id"] for item in (await ordinary.get(PATH)).json()] == [made.json()["id"]]
    assert (await ordinary.patch(f"{PATH}/{made.json()['id']}", json={"description": "x"})).status_code == 403
    assert (await ordinary.delete(f"{PATH}/{made.json()['id']}")).status_code == 403


async def test_project_scope_is_rejected(live):
    owner = await live.signed_in("owner")
    mine = (await owner.post(PATH, json=_stdio())).json()

    created = await owner.post(PATH, json=_stdio(name="p", scope="project", project_id=1))
    bound = await owner.post(f"{PATH}/{mine['id']}/bindings", json={"scope": "project", "project_id": 1})

    assert created.status_code == 422
    assert bound.status_code == 422
    assert await _count(live, McpServer) == 1
    assert await _count(live, McpBinding) == 1


async def test_a_rename_onto_a_taken_name_is_409_and_a_delete_is_final(live):
    owner = await live.signed_in("owner")
    await owner.post(PATH, json=_stdio(name="taken"))
    mine = (await owner.post(PATH, json=_stdio(name="mine"))).json()

    clash = await owner.patch(f"{PATH}/{mine['id']}", json={"name": "taken"})
    again = await owner.post(PATH, json=_stdio(name="taken"))
    gone = await owner.delete(f"{PATH}/{mine['id']}")

    assert clash.status_code == 409
    assert again.status_code == 409
    assert gone.status_code == 204
    assert (await owner.get(f"{PATH}/{mine['id']}")).status_code == 404
    assert (await owner.delete(f"{PATH}/{mine['id']}")).status_code == 404


async def test_a_secret_patch_keeps_masks_and_a_binding_switches_and_unbinds(live):
    owner = await live.signed_in("owner")
    made = (await owner.post(PATH, json=_stdio())).json()

    patched = await owner.patch(f"{PATH}/{made['id']}", json={"env": {"TOKEN": MASK, "EXTRA": "e"}})
    binding = made["bindings"][0]["id"]
    off = await owner.patch(f"/api/mcp/servers/bindings/{binding}", json={"enabled": False})
    removed = await owner.delete(f"/api/mcp/servers/bindings/{binding}")

    assert patched.status_code == 200 and patched.json()["secrets"] == {"env": {"TOKEN": MASK, "EXTRA": MASK}}
    assert SECRET not in patched.text
    assert off.json()["enabled"] is False
    assert removed.status_code == 204
    assert (await owner.get(PATH)).json() == []


async def test_a_stored_server_is_tested_without_returning_its_values(live):
    owner = await live.signed_in("owner")
    command = (await owner.post(PATH, json=_stdio())).json()
    loopback = (await owner.post(PATH, json=_remote(url="http://127.0.0.1:9/mcp"))).json()

    for_command = await owner.post(f"{PATH}/{command['id']}/test")
    for_loopback = await owner.post(f"{PATH}/{loopback['id']}/test")

    assert for_command.status_code == 200
    assert for_command.json()["ok"] is False
    assert for_loopback.status_code == 422
    for answer in (for_command, for_loopback):
        assert SECRET not in answer.text and HEADER_SECRET not in answer.text
        assert "127.0.0.1" not in answer.text


async def test_a_server_whose_values_no_longer_open_is_a_readable_error_not_a_500(live):
    owner = await live.signed_in("owner")
    made = (await owner.post(PATH, json=_stdio())).json()
    async with live.sessions() as db:
        await db.execute(update(McpServer).where(McpServer.id == made["id"]).values(secrets_ciphertext="not-a-token"))
        await db.commit()

    listed = await owner.get(f"{PATH}/{made['id']}")
    changed = await owner.patch(f"{PATH}/{made['id']}", json={"env": {"A": "b"}})
    description = await owner.patch(f"{PATH}/{made['id']}", json={"description": "still works"})

    assert listed.status_code == 200 and listed.json()["secrets"] == {}
    assert changed.status_code == 422 and "set them again" in changed.text
    assert description.status_code == 200


async def _scoped_key(live, client: httpx.AsyncClient, username: str) -> str:
    async with live.sessions() as db:
        await db.execute(update(User).where(User.username == username).values(email_verified=True))
        await db.commit()
    made = await client.post("/api/v1/api-keys/", json={"name": "scoped", "permissions": []})
    assert made.status_code == 201, made.text[:300]

    return str(made.json()["api_key"])


async def test_a_scoped_key_may_read_but_not_write(live):
    admin = await live.signed_in("admin", superuser=True)
    made = (await admin.post(PATH, json=_stdio(scope="global"))).json()
    key = await _scoped_key(live, admin, "admin")

    async with httpx.AsyncClient(base_url=live.base, timeout=30, headers={"X-API-Key": key}) as keyed:
        read = await keyed.get(PATH)
        writes = [
            await keyed.post(PATH, json=_stdio(name="more", scope="global")),
            await keyed.patch(f"{PATH}/{made['id']}", json={"description": "x"}),
            await keyed.delete(f"{PATH}/{made['id']}"),
            await keyed.post(f"{PATH}/{made['id']}/bindings", json={"scope": "user"}),
            await keyed.patch(f"/api/mcp/servers/bindings/{made['bindings'][0]['id']}", json={"enabled": False}),
            await keyed.delete(f"/api/mcp/servers/bindings/{made['bindings'][0]['id']}"),
        ]

    assert read.status_code == 200
    assert [write.status_code for write in writes] == [403] * len(writes)
    assert await _count(live, McpServer) == 1
    assert await _count(live, McpBinding) == 1


async def test_the_sign_in_check_tells_the_web_client_whether_the_account_is_an_administrator(live):
    admin = await live.signed_in("admin", superuser=True)
    ordinary = await live.signed_in("ordinary")

    from_admin = (await admin.get("/api/v1/auth/check-auth")).json()
    from_ordinary = (await ordinary.get("/api/v1/auth/check-auth")).json()

    assert from_admin["user"]["is_superuser"] is True
    assert from_ordinary["user"]["is_superuser"] is False
