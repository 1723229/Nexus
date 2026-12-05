"""Starting and deleting a conversation through two real workers, a real login and a real container.

A placeholder model key is enough: the engine only stores it at create time and no model is called.
"""

import uuid

import httpx
import pytest
import pytest_asyncio
from docker.errors import NotFound
from sqlalchemy import func, select

from src.modules.conversation.exceptions import NoModelCredentialError, NotAllowedToDeleteError
from src.modules.conversation.models import Conversation
from src.modules.model.models import ModelEndpoint
from src.modules.model.sealing import seal
from src.modules.project.models import Project, ProjectMember

MASTER = "gateway-e2e-secret-key-of-at-least-32-bytes"
"""The SECRET_KEY the live fixture starts the workers with, which is the master key keys are sealed under."""
START_TIMEOUT_SECONDS = 150
STARTED = {"tags": {"acpserver": "claude-code"}}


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
        db.add(
            ModelEndpoint(
                agent_kind="claude-code",
                name="placeholder",
                base_url="http://127.0.0.1:9",
                api_key_ciphertext=seal(MASTER, "not-a-real-key"),
                created_by=live.users[by],
                default_model="placeholder-model",
                is_default=True,
            )
        )
        await db.commit()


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


@pytest.mark.parametrize("tags", [{}, {"pinned": "true"}, {"acpserver": "gemini-cli"}])
async def test_a_request_that_names_no_known_adapter_answers_422(live, tags):
    owner = await live.signed_in("owner")

    assert (await owner.post("/api/conversations", json={"tags": tags})).status_code == 422
    assert await _conversations(live) == 0


async def test_a_conversation_is_started_read_through_the_gateway_and_deleted(live, started, gateway_daemon):
    owner = await live.signed_in("owner")
    viewer = await live.signed_in("viewer")
    stranger = await live.signed_in("stranger")
    await _seed_default(live, "owner")
    project = await _project(live, "owner", "viewer")
    frontend_body = {
        **STARTED,
        "project_id": project,
        "agent_profile_id": "profile-1",
        "tool_module_qualnames": {"t": "os"},
        "hook_config": {"pre": "touch /workspace/hooked"},
        "client_tools": [{"name": "x"}],
        "user_id": "telemetry-id",
    }

    made = await owner.post("/api/conversations", json=frontend_body, timeout=START_TIMEOUT_SECONDS)

    assert made.status_code == 201, made.text[:500]
    identifier = made.json()["id"]
    started.append(identifier)
    assert made.json()["agent"]["acp_server"] == "claude-code"
    assert gateway_daemon.containers.get(live.driver.container_name(identifier)).status == "running"
    base = f"/api/conversations/{identifier}"

    for _ in range(6):
        reached = await owner.get(base)

        assert reached.status_code == 200, reached.text[:300]
        assert reached.json()["tags"]["acpserver"] == "claude-code"
        assert not reached.json().get("tool_module_qualnames")
    assert (await viewer.get(base)).status_code == 200

    refused = await viewer.delete(base)
    unseen = await stranger.delete(base)

    assert refused.status_code == 403
    assert refused.json()["detail"] == NotAllowedToDeleteError.public_detail
    assert unseen.status_code == 404
    assert (await owner.get(base)).status_code == 200

    deleted = await owner.delete(base)

    assert deleted.status_code == 200, deleted.text[:300]
    assert deleted.json() == {"success": True}
    for _ in range(4):
        assert (await owner.get(base)).status_code == 404
    assert (await owner.get("/api/conversations/search")).json()["items"] == []
    assert (await owner.delete(base)).status_code == 404
    with pytest.raises(NotFound):
        gateway_daemon.containers.get(live.driver.container_name(identifier))
