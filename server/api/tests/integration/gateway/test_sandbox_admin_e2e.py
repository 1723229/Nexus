"""The administrator's sandbox routes through two real workers, a real login and a real container."""

import asyncio

import httpx
import pytest
from docker.errors import NotFound
from sqlalchemy import func, select, update

from src.modules.sandbox.models import SandboxEvent, SandboxInstance, SandboxQuota
from src.modules.user.models import User
from tests.integration.gateway.conftest import SECRET
from tests.model_routing import seed_selection

BASE = "/api/admin/sandbox"
PLATFORM = {
    "max_live": 12,
    "max_per_user": 4,
    "idle_minutes": 30,
    "retain_days": 14,
    "planning_memory_mib": 768,
    "reserve_percent": 20,
    "memory_mib": 1024,
    "cpu_millicores": 800,
    "pids_limit": 128,
}


async def _events(live) -> list[SandboxEvent]:
    async with live.sessions() as db:
        return list((await db.scalars(select(SandboxEvent).order_by(SandboxEvent.id))).all())


ADMIN_ROUTES = (
    ("GET", "/quota"),
    ("PUT", "/quota"),
    ("PUT", "/quota/users/1"),
    ("DELETE", "/quota/users/1"),
    ("GET", "/instances"),
    ("GET", "/capacity"),
    ("POST", "/instances/x/stop"),
    ("GET", "/events"),
)


async def test_a_signed_out_caller_gets_401_on_every_route(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        for method, path in ADMIN_ROUTES:
            answer = await anonymous.request(method, BASE + path, json=PLATFORM if method == "PUT" else None)
            assert answer.status_code == 401, (method, path, answer.status_code)


async def test_an_ordinary_user_gets_403_on_every_route_and_nothing_changes(live):
    user = await live.signed_in("ordinary")

    for method, path in ADMIN_ROUTES:
        answer = await user.request(method, BASE + path, json=PLATFORM if method == "PUT" else None)
        assert answer.status_code == 403, (method, path, answer.status_code)
    assert await _events(live) == []
    async with live.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(SandboxQuota)) == 0


async def test_an_administrators_scoped_api_key_gets_403_on_every_route(live):
    admin = await live.signed_in("boss", superuser=True)
    async with live.sessions() as db:
        await db.execute(update(User).where(User.id == live.users["boss"]).values(email_verified=True))
        await db.commit()
    made = await admin.post("/api/v1/api-keys/", json={"name": "sandbox-acceptance", "permissions": []})
    assert made.status_code == 201, made.status_code

    async with httpx.AsyncClient(base_url=live.base, timeout=30, headers={"X-API-Key": made.json()["api_key"]}) as keyed:
        for method, path in ADMIN_ROUTES:
            answer = await keyed.request(method, BASE + path, json=PLATFORM if method == "PUT" else None)
            assert answer.status_code == 403, (method, path, answer.status_code)
    assert await _events(live) == []
    async with live.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(SandboxQuota)) == 0


async def test_capacity_uses_docker_and_counts_occupied_slots(live):
    admin = await live.signed_in("boss", superuser=True)
    await live.signed_in("owner")
    await live.open_conversation("owner")
    assert (await admin.put(f"{BASE}/quota", json={**PLATFORM, "max_live": 0})).status_code == 200

    answer = await admin.get(f"{BASE}/capacity")

    assert answer.status_code == 200, answer.text
    result = answer.json()
    assert result["host"]["cpu_millicores"] > 0
    assert result["host"]["memory_mib"] > 0
    assert result["used"] == 1
    assert (result["total"], result["available"], result["admin_limit"]) == (0, 0, 0)


async def test_the_platform_limits_are_set_read_back_and_logged_with_before_and_after(live):
    admin = await live.signed_in("boss", superuser=True)

    first = await admin.put(f"{BASE}/quota", json=PLATFORM)
    read = await admin.get(f"{BASE}/quota")
    second = await admin.put(f"{BASE}/quota", json={**PLATFORM, "max_live": 20, "memory_mib": None})

    assert first.status_code == 200, first.text[:300]
    assert {key: first.json()[key] for key in PLATFORM} == PLATFORM
    assert read.json()["platform"]["max_live"] == 12
    assert second.json()["max_live"] == 20
    assert second.json()["memory_mib"] is None
    logged = [event for event in await _events(live) if event.kind == "quota_changed"]
    assert len(logged) == 2
    assert logged[0].actor_type == "admin" and logged[0].actor_id == live.users["boss"]
    assert logged[0].detail["after"]["max_live"] == 12
    assert logged[1].detail["before"]["max_live"] == 12
    assert logged[1].detail["after"] == {**PLATFORM, "max_live": 20, "memory_mib": None}


async def test_invalid_limits_are_refused_and_nothing_is_stored_or_logged(live):
    admin = await live.signed_in("boss", superuser=True)
    changes = (
        {"max_live": -1},
        {"max_per_user": -1},
        {"idle_minutes": 0},
        {"retain_days": 0},
        {"memory_mib": 255},
        {"memory_mib": 262_145},
        {"cpu_millicores": 99},
        {"pids_limit": 63},
        {"max_live": "many"},
        {"max_live": "12\x00"},
        {"unknown_field": 1},
        {"planning_memory_mib": 0},
        {"reserve_percent": 100},
    )
    for change in changes:
        refused = await admin.put(f"{BASE}/quota", json={**PLATFORM, **change})
        assert refused.status_code == 422, (change, refused.status_code)

    assert await _events(live) == []
    async with live.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(SandboxQuota)) == 0


async def test_a_limit_missing_from_the_platform_body_is_refused(live):
    admin = await live.signed_in("boss", superuser=True)
    body = {key: value for key, value in PLATFORM.items() if key != "retain_days"}

    assert (await admin.put(f"{BASE}/quota", json=body)).status_code == 422


async def test_a_users_own_limits_are_set_listed_changed_and_removed_each_with_a_log_entry(live):
    admin = await live.signed_in("boss", superuser=True)
    await live.signed_in("worker")
    target = live.users["worker"]
    await admin.put(f"{BASE}/quota", json=PLATFORM)

    created = await admin.put(f"{BASE}/quota/users/{target}", json={"max_per_user": 9, "memory_mib": 4096})
    changed = await admin.put(f"{BASE}/quota/users/{target}", json={"max_per_user": 1})
    listed = await admin.get(f"{BASE}/quota")
    removed = await admin.delete(f"{BASE}/quota/users/{target}")
    again = await admin.delete(f"{BASE}/quota/users/{target}")
    after = await admin.get(f"{BASE}/quota")

    assert created.status_code == 200 and created.json()["memory_mib"] == 4096
    assert changed.json()["max_per_user"] == 1
    assert changed.json()["memory_mib"] is None
    assert [(row["user_id"], row["max_per_user"]) for row in listed.json()["users"]] == [(target, 1)]
    assert removed.status_code == 204
    assert again.status_code == 404
    assert after.json()["users"] == []
    scopes = [(event.detail["scope"], event.detail.get("after")) for event in await _events(live)]
    assert scopes[0][0] == "platform"
    assert [after for _, after in scopes[1:]] == [
        {"max_per_user": 9, "memory_mib": 4096, "cpu_millicores": None, "pids_limit": None},
        {"max_per_user": 1, "memory_mib": None, "cpu_millicores": None, "pids_limit": None},
        None,
    ]


async def test_the_platform_only_limits_are_not_accepted_for_a_user(live):
    admin = await live.signed_in("boss", superuser=True)
    await live.signed_in("worker")

    refused = await admin.put(f"{BASE}/quota/users/{live.users['worker']}", json={"max_live": 3})

    assert refused.status_code == 422


async def test_a_bad_user_id_is_refused_before_anything_is_written(live):
    admin = await live.signed_in("boss", superuser=True)
    for user_id in ("0", "-1", "abc", "9999999999999999999999"):
        refused = await admin.put(f"{BASE}/quota/users/{user_id}", json={"max_per_user": 1})
        assert refused.status_code == 422, (user_id, refused.status_code)
    assert await _events(live) == []


async def test_a_limit_for_a_user_who_does_not_exist_is_refused_and_leaves_nothing_behind(live):
    admin = await live.signed_in("boss", superuser=True)

    refused = await admin.put(f"{BASE}/quota/users/2000000000", json={"max_per_user": 1})

    assert refused.status_code == 404
    async with live.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(SandboxQuota)) == 0
    assert await _events(live) == []


async def test_the_instances_list_names_the_owner_and_force_stop_removes_the_real_container(gateway_daemon, live):
    admin = await live.signed_in("boss", superuser=True)
    await live.signed_in("owner")
    await live.open_conversation("owner")

    listed = await admin.get(f"{BASE}/instances")
    stopped = await admin.post(f"{BASE}/instances/{live.conversation_id}/stop")
    again = await admin.post(f"{BASE}/instances/{live.conversation_id}/stop")

    [entry] = listed.json()
    assert entry["conversation_id"] == live.conversation_id
    assert entry["owner"] == "owner" and entry["owner_id"] == live.users["owner"]
    assert entry["state"] == "running"
    assert stopped.status_code == 204, stopped.text[:300]
    with pytest.raises(NotFound):
        gateway_daemon.containers.get(live.driver.container_name(live.conversation_id))
    assert again.status_code == 204
    async with live.sessions() as db:
        states = list((await db.scalars(select(SandboxInstance.state))).all())
    assert states == ["removed"]
    assert (await admin.get(f"{BASE}/instances")).json() == []
    logged = [event for event in await _events(live) if event.kind == "stopped_by_admin"]
    assert [event.detail["had_container"] for event in logged] == [True, False]
    assert {event.conversation_id for event in logged} == {live.conversation_id}
    assert {event.actor_id for event in logged} == {live.users["boss"]}


async def test_a_conversation_that_was_force_stopped_is_still_the_owners_and_reopens(live, gateway_daemon):
    admin = await live.signed_in("boss", superuser=True)
    owner = await live.signed_in("owner")
    async with live.sessions() as db:
        await seed_selection(db, live.users["owner"], SECRET)
    made = await owner.post("/api/conversations", json={}, timeout=120)
    assert made.status_code == 201, made.status_code
    identifier = made.json()["id"]
    endpoint = f"/api/conversations/{identifier}"
    name = live.driver.container_name(identifier)
    old_container = gateway_daemon.containers.get(name).id
    saved = await owner.post(
        f"{endpoint}/events",
        json={"content": [{"type": "text", "text": "Saved before force stop"}], "run": False},
    )
    assert saved.status_code == 200

    assert (await admin.post(f"{BASE}/instances/{identifier}/stop")).status_code == 204
    with pytest.raises(NotFound):
        gateway_daemon.containers.get(name)
    listed = await owner.get("/api/conversations")
    assert [item["id"] for item in listed.json()["items"]] == [identifier]
    history = await owner.get(f"{endpoint}/history", params={"kind": "MessageEvent", "source": "user"})
    assert history.status_code == 200
    assert [item["llm_message"]["content"][0]["text"] for item in history.json()["items"]] == ["Saved before force stop"]

    assert (await owner.post(f"{endpoint}/runtime/ensure", timeout=120)).status_code == 204
    assert gateway_daemon.containers.get(name).id != old_container
    assert (await owner.get(f"{endpoint}/events/count")).status_code == 200
    events = [event for event in await _events(live) if event.conversation_id == identifier]
    assert [event.kind for event in events] == ["created", "stopped_by_admin", "created"]
    assert events[-1].detail["operation"] == "restore"


async def test_the_events_come_newest_first_in_pages_that_cover_all_of_them_once(live):
    admin = await live.signed_in("boss", superuser=True)
    for step in range(7):
        await admin.put(f"{BASE}/quota", json={**PLATFORM, "max_live": 10 + step})

    seen: list[int] = []
    before = None
    pages = 0
    while True:
        params = {"limit": 3, **({"before": before} if before else {})}
        page = (await admin.get(f"{BASE}/events", params=params)).json()
        seen += [item["id"] for item in page["items"]]
        pages += 1
        before = page["next_page_id"]
        if before is None:
            break

    assert seen == sorted(seen, reverse=True)
    assert len(seen) == len(set(seen)) == 7
    assert pages == 3


async def test_the_events_can_be_filtered_by_kind_and_a_bad_page_request_is_refused(live):
    admin = await live.signed_in("boss", superuser=True)
    await admin.put(f"{BASE}/quota", json=PLATFORM)
    await live.signed_in("owner")
    await live.open_conversation("owner")
    await admin.post(f"{BASE}/instances/{live.conversation_id}/stop")

    only_stops = (await admin.get(f"{BASE}/events", params={"kind": "stopped_by_admin"})).json()
    nothing = (await admin.get(f"{BASE}/events", params={"kind": "no_such_kind"})).json()

    assert [item["kind"] for item in only_stops["items"]] == ["stopped_by_admin"]
    assert nothing == {"items": [], "next_page_id": None}
    for params in ({"limit": 0}, {"limit": 201}, {"before": 0}, {"limit": "x"}):
        assert (await admin.get(f"{BASE}/events", params=params)).status_code == 422


async def test_two_administrators_changing_the_limits_at_once_leave_one_row_and_log_both(live):
    first = await live.signed_in("boss", superuser=True)
    second = await live.signed_in("deputy", superuser=True)

    answers = await asyncio.gather(
        *[first.put(f"{BASE}/quota", json={**PLATFORM, "max_live": 100 + step}) for step in range(4)],
        *[second.put(f"{BASE}/quota", json={**PLATFORM, "max_live": 200 + step}) for step in range(4)],
    )

    assert {answer.status_code for answer in answers} == {200}
    async with live.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(SandboxQuota)) == 1
    assert [answer.json()["max_live"] for answer in answers] == [100, 101, 102, 103, 200, 201, 202, 203]
    assert len([event for event in await _events(live) if event.kind == "quota_changed"]) == 8


async def test_replacing_and_removing_a_users_limits_serialize_with_their_audit(live):
    first = await live.signed_in("boss", superuser=True)
    second = await live.signed_in("deputy", superuser=True)
    await live.signed_in("owner")
    user_id = live.users["owner"]
    path = f"{BASE}/quota/users/{user_id}"
    assert (await first.put(path, json={"max_per_user": 5})).status_code == 200

    removed, replaced = await asyncio.gather(first.delete(path), second.put(path, json={"max_per_user": 1}))

    assert removed.status_code == 204
    assert replaced.status_code == 200
    assert replaced.json()["max_per_user"] == 1
    events = await _events(live)
    assert len(events) == 3
    assert events[-1].detail["before"] == (events[-2].detail["after"] or dict.fromkeys(events[-1].detail["before"]))
    users = (await first.get(f"{BASE}/quota")).json()["users"]
    after = events[-1].detail["after"]
    assert {row["user_id"]: row["max_per_user"] for row in users} == ({} if after is None else {user_id: after["max_per_user"]})
