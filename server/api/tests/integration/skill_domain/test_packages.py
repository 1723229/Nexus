"""Directory and ZIP import, fork provenance, package bounds and one-time selection."""

import base64
import io
import zipfile

import httpx2
import pytest

from src.modules.common.resource_selection import InvalidResourceSelection, ResourcePin
from src.modules.skill import packages
from src.modules.skill.service import resolve_for_session

BASE = "/api/skills"


def package(files):
    return {"files": [{"path": path, "content_base64": base64.b64encode(data).decode(), "mode": 0o644} for path, data in files]}


async def test_preview_and_save_exact_bytes_then_fork_a_published_version(auth_client, db_session, test_user, test_user_2):
    files = [("review/SKILL.md", b"# Inspect record"), ("review/refs/qa.bin", bytes([0, 255]))]
    src = package(files)
    directory = (await auth_client.post(BASE + "/import-preview", json=src)).json()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        for path, data in files:
            item = zipfile.ZipInfo(path)
            item.external_attr = 0o100644 << 16
            z.writestr(item, data)
    preview = await auth_client.post(
        BASE + "/import-preview", json={"zip_base64": base64.b64encode(archive.getvalue()).decode()}
    )
    assert preview.status_code == 200 and preview.json()["digest"] == directory["digest"]
    changed = await auth_client.post(BASE + "/import", json={**src, "name": "review", "digest": "0" * 64})
    assert changed.status_code == 409 and (await auth_client.get(BASE)).json() == []
    made = await auth_client.post(BASE + "/import", json={**src, "name": "review", "digest": directory["digest"]})
    assert made.status_code == 201, made.text
    sid = made.json()["id"]
    edited = await auth_client.put(f"{BASE}/{sid}/draft", json={"category": "QA", "triggers": ["review"]})
    assert edited.status_code == 200
    published = (await auth_client.post(f"{BASE}/{sid}/publish")).json()
    await auth_client.patch(f"{BASE}/bindings/{made.json()['bindings'][0]['id']}", json={"enabled": False})
    assert await resolve_for_session(db_session, test_user["id"]) == []
    pin = ResourcePin(resource_id=sid, version_id=published["id"])
    assert [r.name for r in await resolve_for_session(db_session, test_user["id"], [pin])] == ["review"]
    with pytest.raises(InvalidResourceSelection):
        await resolve_for_session(db_session, test_user_2["id"], [pin])
    assert await resolve_for_session(db_session, test_user["id"]) == []
    fork = await auth_client.post(f"{BASE}/{sid}/fork", json={"version": 1, "name": "personal-review"})
    assert fork.status_code == 201
    draft = (await auth_client.get(f"{BASE}/{fork.json()['id']}/versions/1")).json()
    assert draft["parent_version_id"] == pin.version_id and draft["category"] == "QA" and draft["triggers"] == ["review"]
    assert draft["files"] == published["files"]


@pytest.mark.parametrize(
    "paths",
    [
        ["only.txt"],
        ["SKILL.md", "sub/SKILL.md"],
        ["SKILL.md", "a", "a/b"],
        ["SKILL.md", "../escape"],
        ["SKILL.md", ".nexus-complete"],
    ],
)
async def test_rejects_invalid_packages(auth_client, paths):
    answer = await auth_client.post(BASE + "/import-preview", json=package([(p, b"test") for p in paths]))
    assert answer.status_code == 422


async def test_allowed_url_preview_checks_content_again_at_save(auth_client, monkeypatch):
    url = "https://raw.githubusercontent.com/example/project/revision/SKILL.md"
    replies = [b"# Reviewed body", b"# Changed after review"]

    async def source(request):
        assert str(request.url) == url
        return httpx2.Response(200, content=replies.pop(0))

    monkeypatch.setattr(packages, "guarded_client", lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(source)))
    denied = await auth_client.post(BASE + "/import-preview", json={"url": "https://other.example/SKILL.md"})
    assert denied.status_code == 422 and len(replies) == 2
    preview = await auth_client.post(BASE + "/import-preview", json={"url": url})
    assert preview.status_code == 200 and preview.json()["content"] == "# Reviewed body"
    save = await auth_client.post(BASE + "/import", json={"url": url, "digest": preview.json()["digest"], "name": "review"})
    assert save.status_code == 409 and (await auth_client.get(BASE)).json() == []
