"""The conversation routes the API answers itself, through two real workers and a real login."""

import uuid

import httpx

from src.modules.conversation.schemas import IDS_MAX
from src.modules.project.models import Project, ProjectMember


async def _project_of(live, owner, **roles):
    async with live.sessions() as db:
        project = Project(name=f"e2e-{uuid.uuid4().hex[:8]}", created_by=live.users[owner])
        db.add(project)
        await db.commit()
        db.add(ProjectMember(project_id=project.id, user_id=live.users[owner], role="maintainer"))
        for name, role in roles.items():
            db.add(ProjectMember(project_id=project.id, user_id=live.users[name], role=role))
        await db.commit()

        return int(project.id)


async def test_signed_out_callers_get_401_on_every_route_the_api_answers(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        assert (await anonymous.get("/api/conversations")).status_code == 401
        assert (await anonymous.post("/api/conversations/batch", json={"ids": [live.conversation_id]})).status_code == 401
        assert (await anonymous.patch(f"/api/conversations/{live.conversation_id}", json={"title": "x"})).status_code == 401


async def test_the_list_holds_the_callers_conversation_and_nobody_elses(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    await live.open_conversation("owner")

    mine = await owner.get("/api/conversations", params={"limit": 20})
    theirs = await stranger.get("/api/conversations")

    assert mine.status_code == 200, mine.text[:300]
    assert [item["id"] for item in mine.json()["items"]] == [live.conversation_id]
    assert mine.json()["next_page_id"] is None
    assert "agent" not in mine.json()["items"][0]
    assert theirs.status_code == 200
    assert theirs.json()["items"] == []


async def test_a_page_id_nobody_made_answers_422_and_a_limit_past_the_cap_answers_422(live):
    owner = await live.signed_in("owner")

    assert (await owner.get("/api/conversations", params={"page_id": "not-a-cursor"})).status_code == 422
    assert (await owner.get("/api/conversations", params={"limit": 101})).status_code == 422
    assert (await owner.get("/api/conversations", params={"limit": 0})).status_code == 422


async def test_the_batch_read_keeps_the_order_asked_and_answers_null_for_what_is_not_the_callers(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    await live.open_conversation("owner")
    unused = str(uuid.uuid4())

    mine = await owner.post("/api/conversations/batch", json={"ids": [unused, live.conversation_id, unused]})
    theirs = await stranger.post("/api/conversations/batch", json={"ids": [live.conversation_id]})

    assert mine.status_code == 200, mine.text[:300]
    assert [item and item["id"] for item in mine.json()] == [None, live.conversation_id, None]
    assert theirs.json() == [None]


async def test_a_batch_read_past_the_engines_limit_or_with_a_bad_id_answers_422(live):
    owner = await live.signed_in("owner")

    too_many = await owner.post("/api/conversations/batch", json={"ids": [str(uuid.uuid4()) for _ in range(IDS_MAX + 1)]})
    not_a_uuid = await owner.post("/api/conversations/batch", json={"ids": ["search"]})
    none_asked = await owner.post("/api/conversations/batch", json={})

    assert too_many.status_code == 422
    assert not_a_uuid.status_code == 422
    assert none_asked.status_code == 422


async def test_the_creator_renames_and_retags_and_the_list_shows_it(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    url = f"/api/conversations/{live.conversation_id}"

    renamed = await owner.patch(url, json={"title": "  Quarterly plan  "})
    pinned = await owner.patch(url, json={"tags": {"pinned": "true"}})
    listed = (await owner.get("/api/conversations")).json()["items"][0]

    assert renamed.status_code == 200, renamed.text[:300]
    assert renamed.json()["title"] == "Quarterly plan"
    assert pinned.status_code == 200, pinned.text[:300]
    assert pinned.json()["tags"] == {"pinned": "true"}
    assert pinned.json()["title"] == "Quarterly plan"
    assert (listed["title"], listed["tags"]) == ("Quarterly plan", {"pinned": "true"})


async def test_a_bad_update_answers_422_and_changes_nothing(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    url = f"/api/conversations/{live.conversation_id}"

    assert (await owner.patch(url, json={"title": "   "})).status_code == 422
    assert (await owner.patch(url, json={"title": None})).status_code == 422
    assert (await owner.patch(url, json={"tags": {"Pinned": "true"}})).status_code == 422
    assert (await owner.patch(url, json={"tags": {"k": "v" * 257}})).status_code == 422

    assert (await owner.get("/api/conversations")).json()["items"][0]["title"] is None


async def test_a_stranger_cannot_rename_and_cannot_tell_the_conversation_exists(live):
    await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    await live.open_conversation("owner")

    theirs = await stranger.patch(f"/api/conversations/{live.conversation_id}", json={"title": "Taken"})
    unused = await stranger.patch(f"/api/conversations/{uuid.uuid4()}", json={"title": "Taken"})

    assert theirs.status_code == unused.status_code == 404
    assert theirs.json()["detail"] == unused.json()["detail"]


async def test_a_viewer_cannot_list_or_rename_another_owners_conversation(live):
    owner = await live.signed_in("owner")
    viewer = await live.signed_in("viewer")
    project = await _project_of(live, "owner", viewer="viewer")
    await live.open_conversation("owner", project)

    listed = await viewer.get("/api/conversations")
    refused = await viewer.patch(f"/api/conversations/{live.conversation_id}", json={"title": "Taken"})

    assert listed.json()["items"] == []
    assert refused.status_code == 404, refused.text[:300]
    assert (await owner.get("/api/conversations")).json()["items"][0]["title"] is None


async def test_the_routes_the_api_answers_do_not_take_the_gateways_reads_away(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")

    reached_the_engine = await owner.get(f"/api/conversations/{live.conversation_id}")

    assert reached_the_engine.status_code == 200, reached_the_engine.text[:300]
    assert reached_the_engine.json()["id"].replace("-", "") == live.conversation_id.replace("-", "")


async def test_project_maintainer_and_admin_cannot_access_any_part_of_another_users_chat(live):
    owner = await live.signed_in("owner")
    maintainer = await live.signed_in("maintainer")
    admin = await live.signed_in("admin", superuser=True)
    project = await _project_of(live, "owner", maintainer="maintainer")
    await live.open_conversation("owner", project)
    cid = live.conversation_id
    url = f"/api/conversations/{cid}"
    assert (await owner.get("/api/conversations/search")).status_code == 404
    assert (await owner.get("/api/conversations", params={"ids": cid})).status_code == 422
    assert (await owner.post(f"{url}/project", json={"project_id": None})).status_code == 404
    for caller in (maintainer, admin):
        assert (await caller.get("/api/conversations", params={"project_id": project})).json()["items"] == []
        assert (await caller.post("/api/conversations/batch", json={"ids": [cid]})).json() == [None]
        for path in (url, f"{url}/events/search", f"{url}/workspace/readme.md", f"{url}/file/download-trajectory/{cid}"):
            assert (await caller.get(path)).status_code == 404
        for path in ("events", "runtime/ensure", "runtime/stop"):
            assert (await caller.post(f"{url}/{path}", json={})).status_code == 404
        assert (await caller.patch(url, json={"project_id": None})).status_code == 404
        assert (await caller.delete(url)).status_code == 404
    assert (await owner.get(url)).status_code == 200
