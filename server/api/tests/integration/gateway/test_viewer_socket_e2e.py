"""The session socket for a viewer and a member through the full route layer, on real workers, login and engine."""

import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import update
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from src.modules.conversation.models import Conversation
from src.modules.gateway.keys import session_key
from src.modules.project.models import Project, ProjectMember
from src.modules.user.models import User

MASTER = "gateway-e2e-secret-key-of-at-least-32-bytes"
MESSAGE = {"role": "user", "content": [{"type": "text", "text": "hello"}]}
SETTLE_SECONDS = 12
FIRST_FRAME_SECONDS = 30


async def _project_of(live, owner, **roles):
    async with live.sessions() as db:
        project = Project(name=f"socket-{uuid.uuid4().hex[:8]}", created_by=live.users[owner])
        db.add(project)
        await db.commit()
        for name, role in roles.items():
            db.add(ProjectMember(project_id=project.id, user_id=live.users[name], role=role))
        await db.commit()

        return int(project.id)


async def _events(live) -> int:
    """How many events the engine holds, asked of the engine itself and not through the gateway."""
    key = session_key(MASTER, live.conversation_id, 0)
    async with httpx.AsyncClient(base_url=live.endpoint, headers={"x-session-api-key": key}, timeout=30) as http:
        counted = await http.get(f"/api/conversations/{live.conversation_id}/events/count")

    assert counted.status_code == 200, counted.text[:300]

    return int(counted.json())


@pytest.mark.parametrize("role", ["viewer", "member", "maintainer"])
async def test_project_members_cannot_open_the_owners_socket(live, role):
    await live.signed_in("owner")
    member = await live.signed_in("member")
    project = await _project_of(live, "owner", member=role)
    await live.open_conversation("owner", project)
    before = await _events(live)
    with pytest.raises(InvalidStatus) as denied:
        async with connect(
            f"{live.ws}/sockets/session/{live.conversation_id}", additional_headers=live.cookie(member), proxy=None
        ):
            pytest.fail("A foreign project conversation accepted a WebSocket")
    assert denied.value.response.status_code == 403
    assert await _events(live) == before


async def test_revoking_the_handshake_api_key_closes_an_established_socket(live):
    owner = await live.signed_in("owner", superuser=True)
    await live.open_conversation("owner")
    async with live.sessions() as db:
        await db.execute(update(User).where(User.id == live.users["owner"]).values(email_verified=True))
        await db.commit()
    issued = await owner.post(
        "/api/v1/api-keys/", json={"name": "socket grant", "permissions": [], "usage_limits": {"requests_per_minute": 1}}
    )
    assert issued.status_code == 201
    key = issued.json()
    async with connect(
        f"{live.ws}/sockets/session/{live.conversation_id}", additional_headers={"X-API-Key": key["api_key"]}, proxy=None
    ) as socket:
        await asyncio.wait_for(socket.recv(), timeout=FIRST_FRAME_SECONDS)
        assert (await owner.delete(f"/api/v1/api-keys/{key['id']}")).status_code == 204
        async with asyncio.timeout(25):
            with pytest.raises(ConnectionClosed):
                while True:
                    await socket.recv()
        assert socket.close_code == 1008


async def test_limited_key_cannot_mutate_a_conversation_with_session_only_tools(live):
    owner = await live.signed_in("owner", superuser=True)
    await live.open_conversation("owner")
    async with live.sessions() as db:
        await db.execute(update(User).where(User.id == live.users["owner"]).values(email_verified=True))
        await db.execute(
            update(Conversation).where(Conversation.id == live.conversation_id).values(injected={"schedule_tools": True})
        )
        await db.commit()
    issued = await owner.post("/api/v1/api-keys/", json={"name": "control grant", "permissions": []})
    assert issued.status_code == 201
    url = f"/api/conversations/{live.conversation_id}"
    async with httpx.AsyncClient(base_url=live.base, headers={"X-API-Key": issued.json()["api_key"]}) as keyed:
        assert (await keyed.post(url + "/runtime/ensure")).status_code == 404
        assert (await keyed.post(url + "/runtime/stop")).status_code == 404
        assert (await keyed.patch(url, json={"title": "changed"})).status_code == 404
        assert (await keyed.delete(url)).status_code == 404
    assert (await owner.get(url)).status_code == 200
