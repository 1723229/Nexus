"""Membership through the API, with the live account directory and database."""

from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy import update

from src.modules.user.models import User


async def test_project_membership_is_owner_managed_and_batch_updates_are_atomic(live: Any):
    owner = await live.signed_in("owner")
    outsider = await live.signed_in("outsider")
    viewer = await live.signed_in("viewer")
    owner_id = live.users["owner"]
    viewer_id = live.users["viewer"]
    outsider_id = live.users["outsider"]

    response = await owner.post("/api/v1/projects", json={"name": f"Membership {uuid4()}"})
    assert response.status_code == 201, response.text
    project = response.json()
    assert "visibility" not in project
    assert project["created_by"] == owner_id
    path = f"/api/v1/projects/{project['id']}"
    assert [m["user_id"] for m in (await owner.get(f"{path}/members")).json()] == [owner_id]

    assert (await outsider.get(path)).status_code == 404
    assert (await outsider.get(f"{path}/candidates")).status_code == 404
    assert project["id"] not in [row["id"] for row in (await outsider.get("/api/v1/projects")).json()["data"]]
    first = await owner.get(f"{path}/candidates", params={"items_per_page": 1})
    assert first.status_code == 200
    assert first.json()["has_more"]
    assert set(first.json()["data"][0]) == {"user_id", "username", "name"}
    searched = await owner.get(f"{path}/candidates", params={"q": "VIEWER"})
    assert searched.status_code == 200
    assert [row["user_id"] for row in searched.json()["data"]] == [viewer_id]

    members = f"{path}/members"
    initial = {"expected_user_ids": [owner_id], "user_ids": [owner_id, viewer_id]}
    added = await owner.put(members, json=initial)
    assert added.status_code == 200, added.text
    assert {m["user_id"]: m["role"] for m in added.json()} == {owner_id: "maintainer", viewer_id: "member"}
    assert (await owner.put(members, json=initial)).status_code == 200
    assert (await viewer.get(path)).status_code == 200
    assert (await viewer.get(f"{path}/candidates")).status_code == 403
    assert (await viewer.put(members, json=initial)).status_code == 403
    promoted = await owner.patch(f"{members}/{viewer_id}", json={"role": "maintainer"})
    assert promoted.status_code == 200
    assert (await viewer.get(f"{path}/candidates")).status_code == 403
    assert (await viewer.put(members, json=initial)).status_code == 403

    async with live.sessions() as db:
        await db.execute(update(User).where(User.id == owner_id).values(email_verified=True))
        await db.commit()
    key = await owner.post("/api/v1/api-keys/", json={"name": "membership-read-regression", "permissions": []})
    assert key.status_code == 201, key.text
    async with httpx.AsyncClient(base_url=live.base, headers={"X-API-Key": key.json()["api_key"]}) as scoped:
        assert (await scoped.get(f"{path}/candidates")).status_code == 401
        assert (await scoped.put(members, json=initial)).status_code == 401
        assert (await scoped.patch(f"{members}/{viewer_id}", json={"role": "member"})).status_code == 401

    stale = await owner.put(members, json={"expected_user_ids": [owner_id], "user_ids": [owner_id, outsider_id]})
    assert stale.status_code == 409
    assert stale.json()["code"] == "project_members_changed"
    invalid = await owner.put(members, json={"expected_user_ids": [owner_id, viewer_id], "user_ids": [owner_id, 2_000_000_000]})
    assert invalid.status_code == 404
    assert [m["user_id"] for m in (await owner.get(members)).json()] == [owner_id, viewer_id]

    owner_removed = await owner.put(members, json={"expected_user_ids": [owner_id, viewer_id], "user_ids": [viewer_id]})
    assert owner_removed.status_code == 409
    assert owner_removed.json()["code"] == "project_owner_required"
    assert (await owner.delete(f"{members}/{owner_id}")).status_code == 409
    assert (await owner.patch(f"{members}/{owner_id}", json={"role": "member"})).status_code == 409

    removed = await owner.put(members, json={"expected_user_ids": [owner_id, viewer_id], "user_ids": [owner_id]})
    assert removed.status_code == 200
    assert [m["user_id"] for m in removed.json()] == [owner_id]
    assert (await viewer.get(path)).status_code == 404
