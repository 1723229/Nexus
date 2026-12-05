"""The gateway end to end: two real uvicorn workers, a real login, a real engine in a real container."""

import asyncio
import uuid

import httpx
from sqlalchemy import select, update
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from src.modules.project.models import Project, ProjectMember
from src.modules.sandbox.models import SandboxInstance


async def _project_of(live, owner, **roles):
    """A project owned by ``owner`` whose members hold the roles given as name=role."""
    async with live.sessions() as db:
        project = Project(name=f"e2e-{uuid.uuid4().hex[:8]}", created_by=live.users[owner])
        db.add(project)
        await db.commit()
        for name, role in roles.items():
            db.add(ProjectMember(project_id=project.id, user_id=live.users[name], role=role))
        await db.commit()

        return int(project.id)


async def _socket_outcome(url, headers):
    """How a socket ends for the caller: the first frame it gets, or the way it was refused."""
    try:
        async with connect(url, additional_headers=headers, proxy=None) as caller:
            return "frame " + str(await asyncio.wait_for(caller.recv(), timeout=30))[:40]
    except InvalidStatus as refused:
        return f"http {refused.response.status_code}"
    except ConnectionClosed as closed:
        return f"close {closed.rcvd.code if closed.rcvd else None}"


async def test_somebody_signed_out_reaches_nothing(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        answered = await anonymous.get(f"/api/conversations/{live.conversation_id}")

    assert answered.status_code == 401


async def test_the_creator_reaches_the_engine_whichever_worker_answers(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")

    for _ in range(12):
        answered = await owner.get(f"/api/conversations/{live.conversation_id}")

        assert answered.status_code == 200, answered.text[:300]
        assert answered.json()["id"].replace("-", "") == live.conversation_id.replace("-", "")


async def test_somebody_else_and_an_unused_id_get_the_same_404(live):
    await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    await live.open_conversation("owner")

    theirs = await stranger.get(f"/api/conversations/{live.conversation_id}")
    unused = await stranger.get(f"/api/conversations/{uuid.uuid4()}")

    assert theirs.status_code == unused.status_code == 404
    assert theirs.content == unused.content


async def test_a_route_the_gateway_does_not_list_answers_404_even_for_the_creator(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    base = f"/api/conversations/{live.conversation_id}"

    assert (await owner.post(f"{base}/secrets", json={"secrets": {}})).status_code == 404
    assert (await owner.post(f"{base}/fork", json={})).status_code == 404
    assert (await owner.get(f"{base}/runtime")).status_code == 404


async def test_a_viewer_reads_and_is_refused_every_write(live):
    await live.signed_in("owner")
    viewer = await live.signed_in("viewer")
    project = await _project_of(live, "owner", viewer="viewer")
    await live.open_conversation("owner", project)
    base = f"/api/conversations/{live.conversation_id}"

    assert (await viewer.get(base)).status_code == 200
    refused = await viewer.post(f"{base}/run")

    assert refused.status_code == 403
    assert refused.json() == {"detail": "Read-only access."}
    assert (await viewer.post(f"{base}/pause")).status_code == 403


async def test_a_member_writes_through_to_the_engine(live):
    await live.signed_in("owner")
    member = await live.signed_in("member")
    project = await _project_of(live, "owner", member="member")
    await live.open_conversation("owner", project)

    answered = await member.post(f"/api/conversations/{live.conversation_id}/pause")

    assert answered.status_code not in {403, 404, 502, 503}, (answered.status_code, answered.text[:300])


async def test_a_container_that_is_stopping_answers_503_and_asks_to_retry(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    async with live.sessions() as db:
        await db.execute(update(SandboxInstance).values(state="stopping"))
        await db.commit()

    answered = await owner.get(f"/api/conversations/{live.conversation_id}")

    assert answered.status_code == 503
    assert answered.headers["retry-after"] == "5"
    assert "starting or stopping" in answered.text


async def test_the_session_socket_opens_for_the_creator_and_is_refused_to_the_rest(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    await live.open_conversation("owner")
    url = f"{live.ws}/sockets/session/{live.conversation_id}"

    opened = await _socket_outcome(url, live.cookie(owner))
    signed_out = await _socket_outcome(url, {})
    somebody_else = await _socket_outcome(url, live.cookie(stranger))

    assert opened.startswith("frame ") and '"sync"' in opened, opened
    assert not signed_out.startswith("frame "), signed_out
    assert not somebody_else.startswith("frame "), somebody_else


async def _lease_generation(live) -> int:
    async with live.sessions() as db:
        current = await db.scalar(
            select(SandboxInstance.lease_generation).where(SandboxInstance.conversation_id == live.conversation_id)
        )
        assert current is not None
        return int(current)


async def test_a_long_http_request_renews_its_lease_until_the_response(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    url = f"/api/conversations/{live.conversation_id}/bash/execute_bash_command"
    async with asyncio.TaskGroup() as tasks:
        response = tasks.create_task(owner.post(url, json={"command": "sleep 20; printf lease-kept", "timeout": 27}))
        async with asyncio.timeout(19):
            while await _lease_generation(live) < 2:
                assert not response.done()
                await asyncio.sleep(0.2)

    assert response.result().status_code == 200
    assert response.result().json()["stdout"] == "lease-kept"


async def test_an_open_socket_renews_the_lease_after_its_initial_handshake(live):
    owner = await live.signed_in("owner")
    await live.open_conversation("owner")
    url = f"{live.ws}/sockets/session/{live.conversation_id}"

    async with connect(url, additional_headers=live.cookie(owner), proxy=None) as socket:
        await asyncio.wait_for(socket.recv(), timeout=30)
        initial = await _lease_generation(live)
        async with asyncio.timeout(25):
            while await _lease_generation(live) == initial:
                await asyncio.sleep(0.2)
