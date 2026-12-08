"""A conversation's history is read off the data volume, without its sandbox, through two real workers.

The engine runs in a real container and writes its events to the volume the API reads. Each test posts real
messages to it, then asks the API for the history with the container running and with it gone, and compares
what comes back with the engine's own answer to the same question.
"""

import asyncio
import json
import uuid

import httpx
import pytest
from docker.errors import NotFound
from sqlalchemy import select

from src.modules.conversation.models import Conversation
from src.modules.gateway.keys import session_key
from src.modules.project.models import Project, ProjectMember
from src.modules.sandbox.models import SandboxInstance

MASTER = "gateway-e2e-secret-key-of-at-least-32-bytes"
"""The SECRET_KEY the live fixture starts the workers with, which the engine's session key is derived from."""


def _engine(live) -> httpx.AsyncClient:
    key = session_key(MASTER, live.conversation_id, 0)
    return httpx.AsyncClient(base_url=live.endpoint, headers={"x-session-api-key": key}, timeout=30)


async def _say(live, *texts: str) -> None:
    """Save user messages in the engine without starting a model run."""
    async with _engine(live) as http:
        for text in texts:
            posted = await http.post(
                f"/api/conversations/{live.conversation_id}/events",
                json={"role": "user", "content": [{"type": "text", "text": text}], "run": False},
            )
            assert posted.status_code == 200, posted.text[:300]


async def _engine_page(live, **params) -> dict:
    async with _engine(live) as http:
        found = await http.get(f"/api/conversations/{live.conversation_id}/events/search", params=params)

    assert found.status_code == 200, found.text[:300]

    page: dict = found.json()

    return page


async def _stop_container(gateway_daemon, live) -> None:
    """Remove the engine's container, which is what a reclaimed sandbox is, and mark its instance removed."""
    try:
        gateway_daemon.containers.get(live.driver.container_name(live.conversation_id)).remove(force=True)
    except NotFound:
        pass
    async with live.sessions() as db:
        for instance in (
            await db.scalars(select(SandboxInstance).where(SandboxInstance.conversation_id == live.conversation_id))
        ).all():
            instance.state = "removed"
        await db.commit()


def _texts(page: dict) -> list[str]:
    """The user's message texts of a page, in the page's order."""
    found = []
    for item in page["items"]:
        if item.get("kind") == "MessageEvent" and item.get("source") == "user":
            found.append(item["llm_message"]["content"][0]["text"])

    return found


async def _project_of(live, owner, **roles):
    async with live.sessions() as db:
        project = Project(name=f"hist-{uuid.uuid4().hex[:8]}", created_by=live.users[owner])
        db.add(project)
        await db.commit()
        db.add(ProjectMember(project_id=project.id, user_id=live.users[owner], role="maintainer"))
        for name, role in roles.items():
            db.add(ProjectMember(project_id=project.id, user_id=live.users[name], role=role))
        await db.commit()

        return int(project.id)


async def test_a_stopped_conversation_answers_its_history_with_no_container(gateway_daemon, live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, "first", "second", "third")
    url = f"/api/conversations/{live.conversation_id}/history"
    await _stop_container(gateway_daemon, live)

    page = await owner.get(url)

    assert page.status_code == 200, page.text[:300]
    assert _texts(page.json()) == ["first", "second", "third"]
    with pytest.raises(NotFound):
        gateway_daemon.containers.get(live.driver.container_name(live.conversation_id))


@pytest.mark.parametrize("damage", ["missing", "incomplete-json", "invalid-utf8"])
async def test_a_damaged_event_keeps_the_remaining_page_order_and_durable_cursor(gateway_daemon, live, tmp_path, damage):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, "before damage", "keep everything around this", "after damage")
    before = await _engine_page(live, sort_order="TIMESTAMP_DESC")
    await _stop_container(gateway_daemon, live)
    identifier = live.conversation_id
    events = tmp_path / "data" / "sessions" / identifier / "state" / "conversations" / uuid.UUID(identifier).hex / "events"
    middle = next(
        path
        for path in events.glob("event-*.json")
        if "keep everything around this" in str(json.loads(path.read_text(encoding="utf-8")).get("llm_message"))
    )
    damaged_id = json.loads(middle.read_text(encoding="utf-8"))["id"]
    if damage == "missing":
        middle.unlink()
    else:
        middle.write_bytes(b"{" if damage == "incomplete-json" else b"\xff")

    url = f"/api/conversations/{identifier}/history"
    params: dict[str, str | int] = {"limit": 2, "sort_order": "TIMESTAMP_DESC"}
    found = await owner.get(url, params=params)
    assert found.status_code == 200, found.text[:300]
    page = found.json()
    assert page["tail_seq"] == before["tail_seq"]
    items = page["items"].copy()
    seen_cursors: set[str] = set()
    while (cursor := page["next_page_id"]) is not None:
        assert cursor not in seen_cursors
        seen_cursors.add(cursor)
        found = await owner.get(url, params={**params, "page_id": cursor})
        assert found.status_code == 200
        page = found.json()
        assert page["items"][0]["id"] == cursor
        items.extend(page["items"])

    assert seen_cursors
    assert [item["id"] for item in items] == [item["id"] for item in before["items"] if item["id"] != damaged_id]
    assert _texts({"items": items}) == ["after damage", "before damage"]
    with pytest.raises(NotFound):
        gateway_daemon.containers.get(live.driver.container_name(identifier))


async def test_the_history_holds_what_the_engine_returns_for_the_same_question(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, *[f"message {index}" for index in range(7)])
    url = f"/api/conversations/{live.conversation_id}/history"

    for params in (
        {},
        {"sort_order": "TIMESTAMP_DESC"},
        {"limit": 3},
        {"limit": 3, "sort_order": "TIMESTAMP_DESC"},
        {"source": "user"},
        {"source": "agent"},
        {"kind": "MessageEvent", "limit": 2},
        {"body": "MESSAGE 4"},
        {"body": "no such text"},
    ):
        from_disk = (await owner.get(url, params=params)).json()
        from_engine = await _engine_page(live, **params)

        assert [item["id"] for item in from_disk["items"]] == [item["id"] for item in from_engine["items"]], params
        assert from_disk["next_page_id"] == from_engine["next_page_id"], params
        assert from_disk.get("tail_seq") == from_engine.get("tail_seq"), params


async def test_pages_follow_next_page_id_to_the_end_in_both_orders(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, *[f"n{index:02d}" for index in range(11)])
    url = f"/api/conversations/{live.conversation_id}/history"

    for order in ("TIMESTAMP", "TIMESTAMP_DESC"):
        seen: list[str] = []
        page_id = None
        pages = 0
        while True:
            params = {"limit": 4, "sort_order": order, **({"page_id": page_id} if page_id else {})}
            page = (await owner.get(url, params=params)).json()
            seen += [item["id"] for item in page["items"]]
            pages += 1
            page_id = page["next_page_id"]
            if page_id is None:
                break

        everything = await _engine_page(live, limit=100, sort_order=order)
        assert seen == [item["id"] for item in everything["items"]], order
        assert len(seen) == len(set(seen))
        assert pages == -(-len(seen) // 4)


async def test_the_history_is_the_same_with_the_container_running_and_after_it_is_gone(gateway_daemon, live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, "alpha", "beta")
    url = f"/api/conversations/{live.conversation_id}/history"
    running = (await owner.get(url, params={"sort_order": "TIMESTAMP_DESC"})).json()

    await _stop_container(gateway_daemon, live)
    stopped = (await owner.get(url, params={"sort_order": "TIMESTAMP_DESC"})).json()

    assert stopped == running
    assert stopped["tail_seq"] >= 1


async def test_the_history_never_shows_what_the_live_route_hides(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, "hello")
    url = f"/api/conversations/{live.conversation_id}/history"

    from_disk = (await owner.get(url)).json()
    through_gateway = (await owner.get(f"/api/conversations/{live.conversation_id}/events/search")).json()

    kinds = {item.get("kind") for item in from_disk["items"]}
    assert "SystemPromptEvent" not in kinds
    assert "LLMCompletionLogEvent" not in kinds
    assert from_disk == through_gateway


async def test_a_new_event_appears_on_the_next_read(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, "one")
    url = f"/api/conversations/{live.conversation_id}/history"
    first = _texts((await owner.get(url)).json())

    await _say(live, "two")
    second = _texts((await owner.get(url)).json())

    assert first == ["one"]
    assert second == ["one", "two"]


async def test_a_conversation_that_never_ran_has_an_empty_page_and_nothing_is_created(live, tmp_path):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    fresh = str(uuid.uuid4())
    async with live.sessions() as db:
        db.add(Conversation(id=fresh, owner_id=live.users["owner"], execution_snapshot={}))
        await db.commit()
    root = tmp_path / "data" / "sessions" / fresh

    page = await owner.get(f"/api/conversations/{fresh}/history")

    assert page.status_code == 200
    assert page.json() == {"items": [], "next_page_id": None}
    assert not root.exists()


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 101}, {"limit": "many"}, {"sort_order": "SIDEWAYS"}],
)
async def test_a_bad_query_answers_422_before_touching_the_volume(live, params):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")

    refused = await owner.get(f"/api/conversations/{live.conversation_id}/history", params=params)

    assert refused.status_code == 422


async def test_an_unknown_page_id_starts_from_the_beginning_like_the_engine(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, "a", "b", "c")
    url = f"/api/conversations/{live.conversation_id}/history"

    from_disk = (await owner.get(url, params={"page_id": "not-an-event", "limit": 2})).json()
    from_engine = await _engine_page(live, page_id="not-an-event", limit=2)

    assert [item["id"] for item in from_disk["items"]] == [item["id"] for item in from_engine["items"]]
    assert from_disk["next_page_id"] == from_engine["next_page_id"]


async def test_only_the_owner_reads_the_history_and_a_stranger_gets_404(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    await live.open_conversation("owner")
    await _say(live, "private")
    url = f"/api/conversations/{live.conversation_id}/history"

    assert (await owner.get(url)).status_code == 200
    assert (await stranger.get(url)).status_code == 404
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        assert (await anonymous.get(url)).status_code == 401


@pytest.mark.parametrize("role", ["viewer", "member", "maintainer"])
async def test_project_members_do_not_read_a_conversation_they_do_not_own(live, role):
    await live.signed_in("owner")
    member = await live.signed_in("member")
    project = await _project_of(live, "owner", member=role)
    await live.open_conversation("owner", project)
    await _say(live, "inside the project")

    refused = await member.get(f"/api/conversations/{live.conversation_id}/history")

    assert refused.status_code == 404


async def test_a_deleted_conversation_has_no_history(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, "doomed")
    url = f"/api/conversations/{live.conversation_id}/history"
    assert (await owner.get(url)).status_code == 200

    gone = await owner.delete(f"/api/conversations/{live.conversation_id}")
    assert gone.status_code in (200, 202, 204), gone.text[:300]

    assert (await owner.get(url)).status_code == 404


async def test_readers_at_the_same_time_all_get_the_whole_history(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    await _say(live, *[f"c{index}" for index in range(5)])
    url = f"/api/conversations/{live.conversation_id}/history"

    pages = await asyncio.gather(*[owner.get(url) for _ in range(12)])

    assert {page.status_code for page in pages} == {200}
    assert {tuple(_texts(page.json())) for page in pages} == {("c0", "c1", "c2", "c3", "c4")}
