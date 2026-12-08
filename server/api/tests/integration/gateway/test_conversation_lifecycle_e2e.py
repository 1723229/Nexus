"""Starting and deleting a conversation through two real workers, a real login and a real container.

A placeholder model key is enough: the engine only stores it at create time and no model is called.
"""

import json
import uuid

import httpx
import pytest
import pytest_asyncio
from docker.errors import NotFound
from sqlalchemy import func, select

from src.modules.conversation.exceptions import NoModelCredentialError
from src.modules.conversation.models import Conversation
from src.modules.conversation.status_sync import sync_status
from src.modules.project.models import Project, ProjectMember
from tests.model_routing import seed_selection

MASTER = "gateway-e2e-secret-key-of-at-least-32-bytes"
"""The SECRET_KEY the live fixture starts the workers with, which is the master key keys are sealed under."""
START_TIMEOUT_SECONDS = 150
STARTED: dict[str, str] = {}


@pytest_asyncio.fixture
async def started(gateway_daemon, live):
    """Ids of the conversations a test started; their containers are removed afterwards."""
    ids: list[str] = []

    yield ids

    for identifier in ids:
        try:
            gateway_daemon.containers.get(live.driver.container_name(identifier)).remove(force=True)
        except NotFound:
            pass


async def _seed_default(live, by: str) -> None:
    async with live.sessions() as db:
        await seed_selection(db, live.users[by], MASTER)


async def _project(live, owner: str, viewer: str) -> int:
    """A project the owner maintains and the viewer may only read."""
    async with live.sessions() as db:
        project = Project(name=f"lifecycle-{uuid.uuid4().hex[:8]}", created_by=live.users[owner])
        db.add(project)
        await db.commit()
        db.add(ProjectMember(project_id=project.id, user_id=live.users[owner], role="maintainer"))
        db.add(ProjectMember(project_id=project.id, user_id=live.users[viewer], role="viewer"))
        await db.commit()

        return int(project.id)


async def _conversations(live) -> int:
    async with live.sessions() as db:
        return int((await db.execute(select(func.count()).select_from(Conversation))).scalar_one())


async def test_stuck_is_reported_by_the_engine_after_restore_and_stored_without_conversion(live, started, tmp_path):
    owner = await live.signed_in("owner")
    await _seed_default(live, "owner")
    identifier = uuid.uuid4()
    started.append(str(identifier))
    made = await owner.post("/api/conversations", json={"conversation_id": str(identifier)}, timeout=START_TIMEOUT_SECONDS)
    assert made.status_code == 201, made.text[:500]
    endpoint = f"/api/conversations/{identifier}"
    assert (await owner.post(f"{endpoint}/runtime/stop")).status_code == 204

    path = tmp_path / "data" / "sessions" / str(identifier) / "state" / "conversations" / identifier.hex / "base_state.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["execution_status"] = "stuck"
    path.write_text(json.dumps(saved), encoding="utf-8")

    reopened = await owner.post(f"{endpoint}/runtime/ensure", timeout=START_TIMEOUT_SECONDS)
    assert reopened.status_code == 204, reopened.text[:500]
    engine = await owner.get(endpoint)
    assert engine.status_code == 200
    assert engine.json()["execution_status"] == "stuck"

    async with live.sessions() as db, httpx.AsyncClient(timeout=30) as client:
        synced = await sync_status(db, client=client, master_key=MASTER)
    assert synced.changed == 1
    [row] = (await owner.post("/api/conversations/batch", json={"ids": [str(identifier)]})).json()
    assert row["execution_status"] == "stuck"


async def test_somebody_signed_out_can_neither_start_nor_delete(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        assert (await anonymous.post("/api/conversations", json=STARTED)).status_code == 401
        assert (await anonymous.delete(f"/api/conversations/{uuid.uuid4()}")).status_code == 401


async def test_a_caller_with_no_model_credentials_is_told_so_and_nothing_is_written(live):
    owner = await live.signed_in("owner")

    refused = await owner.post("/api/conversations", json=STARTED)

    assert refused.status_code == 422, refused.text[:300]
    assert refused.json()["detail"] == NoModelCredentialError.public_detail
    assert await _conversations(live) == 0


@pytest.mark.parametrize("override", [{"tags": {"acpserver": "codex"}}, {"agent_profile_id": "client"}, {"user_id": "other"}])
async def test_client_execution_overrides_are_rejected(live, override):
    owner = await live.signed_in("owner")
    assert (await owner.post("/api/conversations", json=override)).status_code == 422
    assert await _conversations(live) == 0


async def test_a_conversation_is_started_read_through_the_gateway_and_deleted(live, started, gateway_daemon):
    owner = await live.signed_in("owner")
    viewer = await live.signed_in("viewer")
    stranger = await live.signed_in("stranger")
    await _seed_default(live, "owner")
    project = await _project(live, "owner", "viewer")
    frontend_body = {"project_id": project}

    made = await owner.post("/api/conversations", json=frontend_body, timeout=START_TIMEOUT_SECONDS)

    assert made.status_code == 201, made.text[:500]
    identifier = made.json()["id"]
    started.append(identifier)
    assert "agent" not in made.json()
    assert gateway_daemon.containers.get(live.driver.container_name(identifier)).status == "running"
    base = f"/api/conversations/{identifier}"

    for _ in range(6):
        reached = await owner.get(base)

        assert reached.status_code == 200, reached.text[:300]
        assert "acpserver" not in reached.text and "agent" not in reached.json()
        assert not reached.json().get("tool_module_qualnames")
    assert (await viewer.get(base)).status_code == 404

    refused = await viewer.delete(base)
    unseen = await stranger.delete(base)

    assert refused.status_code == 404
    assert refused.json()["detail"] == unseen.json()["detail"]
    assert unseen.status_code == 404
    assert (await owner.get(base)).status_code == 200

    deleted = await owner.delete(base)

    assert deleted.status_code == 200, deleted.text[:300]
    assert deleted.json() == {"success": True}
    for _ in range(4):
        assert (await owner.get(base)).status_code == 404
    assert (await owner.get("/api/conversations")).json()["items"] == []
    assert (await owner.delete(base)).status_code == 404
    with pytest.raises(NotFound):
        gateway_daemon.containers.get(live.driver.container_name(identifier))
