"""The session socket for a viewer and a member through the full route layer, on real workers, login and engine."""

import asyncio
import json
import time
import uuid

import httpx
import pytest
from sqlalchemy import delete, update
from websockets.asyncio.client import connect

from src.modules.gateway.keys import session_key
from src.modules.project.models import Project, ProjectMember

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


async def test_a_viewers_frames_never_reach_the_engine_and_the_socket_stays_open(live):
    await live.signed_in("owner")
    viewer = await live.signed_in("viewer")
    project = await _project_of(live, "owner", viewer="viewer")
    await live.open_conversation("owner", project)
    before = await _events(live)
    url = f"{live.ws}/sockets/session/{live.conversation_id}"

    async with connect(url, additional_headers=live.cookie(viewer), proxy=None) as caller:
        first = json.loads(await asyncio.wait_for(caller.recv(), timeout=FIRST_FRAME_SECONDS))
        await caller.send(json.dumps(MESSAGE))
        await caller.send(json.dumps({"type": "auth", "session_api_key": "forged"}))
        await caller.send("not json at all")
        await asyncio.sleep(SETTLE_SECONDS)

        # the socket is still open: dropped frames do not end it
        await caller.ping()

    assert first["type"] == "sync"
    assert await _events(live) == before


async def test_a_members_message_is_stored_by_the_engine_through_the_same_route(live):
    await live.signed_in("owner")
    member = await live.signed_in("member")
    project = await _project_of(live, "owner", member="member")
    await live.open_conversation("owner", project)
    before = await _events(live)
    url = f"{live.ws}/sockets/session/{live.conversation_id}"

    async with connect(url, additional_headers=live.cookie(member), proxy=None) as caller:
        await asyncio.wait_for(caller.recv(), timeout=FIRST_FRAME_SECONDS)
        await caller.send(json.dumps(MESSAGE))

        deadline = time.monotonic() + SETTLE_SECONDS
        while time.monotonic() < deadline and await _events(live) <= before:
            await asyncio.sleep(1)

    assert await _events(live) > before


@pytest.mark.parametrize("removed", [False, True])
async def test_open_project_socket_closes_when_membership_is_reduced(live, removed):
    await live.signed_in("owner")
    member = await live.signed_in("member")
    project = await _project_of(live, "owner", member="member")
    await live.open_conversation("owner", project)
    url = f"{live.ws}/sockets/session/{live.conversation_id}"
    async with connect(url, additional_headers=live.cookie(member), proxy=None) as caller:
        await asyncio.wait_for(caller.recv(), timeout=FIRST_FRAME_SECONDS)
        async with live.sessions() as db:
            change = delete(ProjectMember) if removed else update(ProjectMember).values(role="viewer")
            await db.execute(change.where(ProjectMember.project_id == project, ProjectMember.user_id == live.users["member"]))
            await db.commit()
        await asyncio.wait_for(caller.wait_closed(), timeout=20)
        assert caller.close_code == 1008
