"""The skill registry through the full route layer, on two real workers and a real login."""

import base64
import hashlib

import httpx
from sqlalchemy import func, select, update

from src.modules.skill.models import Skill, SkillBinding, SkillFile, SkillVersion
from src.modules.user.models import User

PATH = "/api/skills-registry"
SCRIPT = b"#!/bin/sh\necho ran\n"
FILE_ROW = {
    "path": "scripts/run.sh",
    "mode": 0o755,
    "size": len(SCRIPT),
    "sha256": hashlib.sha256(SCRIPT).hexdigest(),
}


def _encoded(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _skill(**change: object) -> dict[str, object]:
    return {
        "name": "report",
        "description": "Write the report",
        "content": "# Report\nRun scripts/run.sh",
        "files": [{"path": "scripts/run.sh", "mode": 0o755, "content_base64": _encoded(SCRIPT)}],
        **change,
    }


async def _count(live, model) -> int:
    async with live.sessions() as db:
        return int((await db.execute(select(func.count()).select_from(model))).scalar_one())


async def _published(owner: httpx.AsyncClient, **change: object) -> dict:
    made = await owner.post(PATH, json=_skill(**change))
    assert made.status_code == 201, made.text[:300]
    skill = dict(made.json())
    published = await owner.post(f"{PATH}/{skill['id']}/publish")
    assert published.status_code == 200, published.text[:300]

    return skill


async def test_somebody_signed_out_reaches_none_of_it(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        answers = [
            await anonymous.get(PATH),
            await anonymous.post(PATH, json=_skill()),
            await anonymous.get(f"{PATH}/1"),
            await anonymous.patch(f"{PATH}/1", json={"name": "x"}),
            await anonymous.delete(f"{PATH}/1"),
            await anonymous.get(f"{PATH}/1/versions"),
            await anonymous.post(f"{PATH}/1/versions"),
            await anonymous.get(f"{PATH}/1/versions/1"),
            await anonymous.put(f"{PATH}/1/draft", json={"content": "x"}),
            await anonymous.post(f"{PATH}/1/publish"),
            await anonymous.post(f"{PATH}/1/versions/1/rollback"),
            await anonymous.get(f"{PATH}/1/versions/1/files/scripts/run.sh"),
            await anonymous.post(f"{PATH}/1/bindings", json={"scope": "user"}),
            await anonymous.patch(f"{PATH}/bindings/1", json={"enabled": False}),
            await anonymous.delete(f"{PATH}/bindings/1"),
        ]

    assert [answer.status_code for answer in answers] == [401] * len(answers)


async def test_a_created_skill_is_a_draft_until_it_is_published(live):
    owner = await live.signed_in("owner")

    made = await owner.post(PATH, json=_skill())
    skill = made.json()
    published = await owner.post(f"{PATH}/{skill['id']}/publish")
    read = await owner.get(f"{PATH}/{skill['id']}")

    assert made.status_code == 201, made.text[:300]
    assert skill["published"] is None and skill["has_draft"] is True
    assert skill["bindings"][0]["scope"] == "user"
    assert published.status_code == 200 and published.json()["status"] == "published"
    assert read.json()["published"]["version"] == 1 and read.json()["has_draft"] is False


async def test_a_file_keeps_its_bytes_and_its_mode_and_comes_back_as_an_attachment(live):
    owner = await live.signed_in("owner")
    skill = await _published(owner)

    version = await owner.get(f"{PATH}/{skill['id']}/versions/1")
    downloaded = await owner.get(f"{PATH}/{skill['id']}/versions/1/files/scripts/run.sh")

    assert version.json()["files"] == [FILE_ROW]
    assert downloaded.status_code == 200 and downloaded.content == SCRIPT
    assert downloaded.headers["content-type"] == "application/octet-stream"
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert downloaded.headers["content-disposition"].startswith("attachment")
    async with live.sessions() as db:
        stored = (await db.execute(select(SkillFile.mode, SkillFile.content))).one()
    assert stored.mode == 0o755 and bytes(stored.content) == SCRIPT


async def test_two_workers_answer_the_same_list(live):
    owner = await live.signed_in("owner")
    await _published(owner)

    answers = [await owner.get(PATH) for _ in range(12)]

    assert {answer.status_code for answer in answers} == {200}
    assert len({tuple(item["id"] for item in answer.json()) for answer in answers}) == 1


async def test_a_new_version_goes_through_draft_publish_and_rollback(live):
    owner = await live.signed_in("owner")
    skill = await _published(owner)

    draft = await owner.post(f"{PATH}/{skill['id']}/versions")
    edited = await owner.put(f"{PATH}/{skill['id']}/draft", json={"content": "# Report v2", "note": "second"})
    second = await owner.post(f"{PATH}/{skill['id']}/publish")
    versions = (await owner.get(f"{PATH}/{skill['id']}/versions")).json()
    back = await owner.post(f"{PATH}/{skill['id']}/versions/1/rollback")
    after = (await owner.get(f"{PATH}/{skill['id']}/versions")).json()

    assert draft.status_code == 201 and draft.json()["version"] == 2 and draft.json()["status"] == "draft"
    assert draft.json()["files"] == [FILE_ROW]
    assert edited.status_code == 200 and second.status_code == 200
    assert {item["version"]: item["status"] for item in versions} == {1: "archived", 2: "published"}
    assert back.status_code == 200
    assert {item["version"]: item["status"] for item in after} == {1: "published", 2: "archived"}
    assert (await owner.get(f"{PATH}/{skill['id']}/versions/2")).json()["content"] == "# Report v2"
    async with live.sessions() as db:
        published = (
            await db.execute(select(func.count()).select_from(SkillVersion).where(SkillVersion.status == "published"))
        ).scalar_one()
    assert published == 1


async def test_a_published_version_cannot_be_edited_and_a_second_draft_is_refused(live):
    owner = await live.signed_in("owner")
    skill = await _published(owner)

    no_draft = await owner.put(f"{PATH}/{skill['id']}/draft", json={"content": "changed"})
    first = await owner.post(f"{PATH}/{skill['id']}/versions")
    second = await owner.post(f"{PATH}/{skill['id']}/versions")

    assert no_draft.status_code in (404, 409, 422)
    assert first.status_code == 201
    assert second.status_code in (409, 422)
    assert (await owner.get(f"{PATH}/{skill['id']}/versions/1")).json()["content"] == _skill()["content"]


async def test_somebody_elses_own_scope_skill_is_neither_listed_nor_readable(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    skill = await _published(owner)
    base = f"{PATH}/{skill['id']}"

    assert (await stranger.get(PATH)).json() == []
    answers = [
        await stranger.get(base),
        await stranger.patch(base, json={"name": "mine"}),
        await stranger.delete(base),
        await stranger.get(f"{base}/versions"),
        await stranger.post(f"{base}/versions"),
        await stranger.get(f"{base}/versions/1"),
        await stranger.put(f"{base}/draft", json={"content": "x"}),
        await stranger.post(f"{base}/publish"),
        await stranger.post(f"{base}/versions/1/rollback"),
        await stranger.get(f"{base}/versions/1/files/scripts/run.sh"),
        await stranger.post(f"{base}/bindings", json={"scope": "user"}),
    ]

    assert [answer.status_code for answer in answers] == [404] * len(answers)
    assert (await owner.get(base)).json()["published"]["version"] == 1


async def test_a_global_skill_is_for_an_administrator_to_make_and_to_change(live):
    admin = await live.signed_in("admin", superuser=True)
    ordinary = await live.signed_in("ordinary")

    refused = await ordinary.post(PATH, json=_skill(scope="global"))
    skill = await _published(admin, scope="global")
    base = f"{PATH}/{skill['id']}"

    assert refused.status_code == 403
    assert await _count(live, Skill) == 1
    assert [item["id"] for item in (await ordinary.get(PATH)).json()] == [skill["id"]]
    assert (await ordinary.get(f"{base}/versions/1")).status_code == 200
    assert (await ordinary.patch(base, json={"name": "mine"})).status_code == 403
    assert (await ordinary.delete(base)).status_code == 403
    assert (await ordinary.post(f"{base}/versions")).status_code == 403
    assert (await ordinary.post(f"{base}/bindings", json={"scope": "global"})).status_code == 403


async def test_a_draft_is_seen_only_by_somebody_who_may_change_the_skill(live):
    admin = await live.signed_in("admin", superuser=True)
    ordinary = await live.signed_in("ordinary")
    skill = await _published(admin, scope="global")
    await admin.post(f"{PATH}/{skill['id']}/versions")
    await admin.put(f"{PATH}/{skill['id']}/draft", json={"content": "# Not ready"})

    seen_by_admin = (await admin.get(f"{PATH}/{skill['id']}/versions")).json()
    seen_by_other = (await ordinary.get(f"{PATH}/{skill['id']}/versions")).json()

    assert {item["status"] for item in seen_by_admin} == {"published", "draft"}
    assert {item["status"] for item in seen_by_other} == {"published"}
    assert (await ordinary.get(f"{PATH}/{skill['id']}/versions/2")).status_code == 404


async def test_the_project_scope_is_not_offered_yet(live):
    owner = await live.signed_in("owner")
    skill = await _published(owner)

    created = await owner.post(PATH, json=_skill(name="p", scope="project"))
    bound = await owner.post(f"{PATH}/{skill['id']}/bindings", json={"scope": "project", "project_id": 1})

    assert created.status_code == 422 and bound.status_code == 422
    assert await _count(live, Skill) == 1
    assert await _count(live, SkillBinding) == 1


async def test_a_path_that_leaves_the_directory_and_a_bad_mode_are_refused_and_change_nothing(live):
    owner = await live.signed_in("owner")

    refused = []
    for path in ("../escape.sh", "/etc/passwd", "a/../../b", "a\\b", "a//b"):
        files = [{"path": path, "mode": 0o644, "content_base64": _encoded(b"x")}]
        refused.append(await owner.post(PATH, json=_skill(files=files)))
    bad_mode = await owner.post(PATH, json=_skill(files=[{"path": "a.sh", "mode": 0o77777, "content_base64": _encoded(b"x")}]))
    not_base64 = await owner.post(PATH, json=_skill(files=[{"path": "a.sh", "mode": 0o644, "content_base64": "***"}]))

    assert [answer.status_code for answer in refused] == [422] * len(refused)
    assert bad_mode.status_code == 422 and not_base64.status_code == 422
    assert await _count(live, Skill) == 0


async def test_a_rename_onto_a_taken_name_is_409_and_a_delete_is_final_and_keeps_the_versions(live):
    owner = await live.signed_in("owner")
    await _published(owner, name="taken")
    mine = await _published(owner, name="mine")

    clash = await owner.patch(f"{PATH}/{mine['id']}", json={"name": "taken"})
    again = await owner.post(PATH, json=_skill(name="taken"))
    gone = await owner.delete(f"{PATH}/{mine['id']}")

    assert clash.status_code == 409 and again.status_code == 409
    assert gone.status_code == 204
    assert (await owner.get(f"{PATH}/{mine['id']}")).status_code == 404
    assert (await owner.delete(f"{PATH}/{mine['id']}")).status_code == 404
    assert [item["name"] for item in (await owner.get(PATH)).json()] == ["taken"]
    async with live.sessions() as db:
        left = (
            await db.execute(select(func.count()).select_from(SkillVersion).where(SkillVersion.skill_id == mine["id"]))
        ).scalar_one()
        bindings = (
            await db.execute(select(func.count()).select_from(SkillBinding).where(SkillBinding.skill_id == mine["id"]))
        ).scalar_one()
    assert left == 1 and bindings == 0


async def test_a_binding_switches_and_unbinds(live):
    owner = await live.signed_in("owner")
    skill = await _published(owner)
    binding = skill["bindings"][0]["id"]

    off = await owner.patch(f"{PATH}/bindings/{binding}", json={"enabled": False})
    removed = await owner.delete(f"{PATH}/bindings/{binding}")

    assert off.status_code == 200 and off.json()["enabled"] is False
    assert removed.status_code == 204
    assert (await owner.get(PATH)).json() == []


async def _scoped_key(live, client: httpx.AsyncClient, username: str) -> str:
    async with live.sessions() as db:
        await db.execute(update(User).where(User.username == username).values(email_verified=True))
        await db.commit()
    made = await client.post("/api/v1/api-keys/", json={"name": "scoped", "permissions": []})
    assert made.status_code == 201, made.text[:300]

    return str(made.json()["api_key"])


async def test_a_scoped_key_may_read_but_not_write(live):
    admin = await live.signed_in("admin", superuser=True)
    skill = await _published(admin, scope="global")
    key = await _scoped_key(live, admin, "admin")
    base = f"{PATH}/{skill['id']}"

    async with httpx.AsyncClient(base_url=live.base, timeout=30, headers={"X-API-Key": key}) as keyed:
        read = await keyed.get(PATH)
        writes = [
            await keyed.post(PATH, json=_skill(name="more", scope="global")),
            await keyed.patch(base, json={"name": "other"}),
            await keyed.delete(base),
            await keyed.post(f"{base}/versions"),
            await keyed.put(f"{base}/draft", json={"content": "x"}),
            await keyed.post(f"{base}/publish"),
            await keyed.post(f"{base}/versions/1/rollback"),
            await keyed.post(f"{base}/bindings", json={"scope": "user"}),
            await keyed.patch(f"{PATH}/bindings/{skill['bindings'][0]['id']}", json={"enabled": False}),
            await keyed.delete(f"{PATH}/bindings/{skill['bindings'][0]['id']}"),
        ]

    assert read.status_code == 200
    assert [write.status_code for write in writes] == [403] * len(writes)
    assert await _count(live, Skill) == 1
    assert await _count(live, SkillBinding) == 1
