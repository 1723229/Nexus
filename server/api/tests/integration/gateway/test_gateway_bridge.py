"""The socket bridge in front of a real engine in a real container, behind a real HTTP server."""

import asyncio
import json
import os
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import docker
import httpx
import pytest
import pytest_asyncio
import uvicorn
from docker.errors import ImageNotFound, NotFound
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.gateway.bridge import bridge
from src.modules.sandbox.launch import LaunchSpec, Mount

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
SESSION_KEY = "bridge-test-session-key"
ALIVE_TIMEOUT_SECONDS = 90
SETTLE_SECONDS = 20
UNREACHABLE = "http://127.0.0.1:1"
MESSAGE = {"role": "user", "content": [{"type": "text", "text": "hello"}]}


def _writable_dir(path: Path) -> Path:
    path.mkdir(parents=True)
    path.chmod(0o777)

    return path


@pytest.fixture(scope="module")
def daemon() -> docker.DockerClient:
    reason = unavailable()
    if reason is not None:
        pytest.fail(f"the Docker daemon cannot be used: {reason}")

    client = docker.from_env()
    try:
        client.images.get(IMAGE)
    except ImageNotFound:
        pytest.fail(f"{IMAGE} is not built on this host; run sandbox/build.sh from the repository root")

    return client


@pytest_asyncio.fixture
async def engine(daemon: docker.DockerClient, tmp_path: Path) -> AsyncIterator[tuple[str, str]]:
    """A real engine with one conversation in it, as (address, conversation id).

    The conversation is created with keys that are not real, so it never reaches a model: what
    these tests look at is which frames arrive, and a message is stored whether or not it runs.
    """
    state = _writable_dir(tmp_path / "state")
    workspace = _writable_dir(tmp_path / "workspace")
    spec = LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        environment={
            "NEXUS_SESSION_API_KEYS_0": SESSION_KEY,
            "NEXUS_SECRET_KEY": "bridge-test-engine-secret-key",
            "NEXUS_CONVERSATIONS_PATH": str(_writable_dir(state / "conversations")),
            "NEXUS_PERSISTENCE_DIR": str(_writable_dir(state / "persistence")),
            "HOME": str(_writable_dir(state / "home")),
        },
        mounts=(Mount(source=str(state), target=str(state)), Mount(source=str(workspace), target="/workspace")),
        labels={"nexus.test": "gateway-bridge"},
    )
    driver = DockerSandboxDriver(deployment="test", client=daemon)
    running = await driver.launch(spec)
    conversation_id = str(uuid.uuid4())

    try:
        async with httpx.AsyncClient(base_url=running.endpoint, headers={"x-session-api-key": SESSION_KEY}, timeout=30) as http:
            for _ in range(ALIVE_TIMEOUT_SECONDS):
                try:
                    if (await http.get("/alive")).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(1)
            else:
                pytest.fail(f"the engine did not answer /alive within {ALIVE_TIMEOUT_SECONDS} seconds")

            created = await http.post(
                "/api/conversations",
                json={
                    "conversation_id": conversation_id,
                    "workspace": {"working_dir": "/workspace"},
                    "agent_settings": {"agent_kind": "acp", "acp_server": "claude-code", "acp_model": "none"},
                    "secrets": {
                        "ANTHROPIC_API_KEY": {"kind": "StaticSecret", "value": "not-a-real-key"},
                        "ANTHROPIC_BASE_URL": {"kind": "StaticSecret", "value": "http://127.0.0.1:9"},
                    },
                },
            )
            assert created.status_code == 201, created.text[:500]

        yield running.endpoint, conversation_id
    finally:
        try:
            daemon.containers.get(driver.container_name(spec.conversation_id)).remove(force=True)
        except NotFound:
            pass


async def _serve(endpoint: str, session_key: str) -> AsyncIterator[str]:
    """A real server whose /ws/{id} bridges to the engine; ``?write=1`` stands for a writer."""

    async def socket(websocket: WebSocket) -> None:
        await bridge(
            websocket,
            endpoint,
            websocket.path_params["cid"],
            session_key,
            can_write=websocket.query_params.get("write") == "1",
        )

    app = Starlette(routes=[WebSocketRoute("/ws/{cid}", socket)])
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(100):
            if server.started:
                break
            await asyncio.sleep(0.1)
        else:
            pytest.fail("the test gateway did not start")

        yield f"ws://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        await task


async def _events(endpoint: str, conversation_id: str) -> int:
    async with httpx.AsyncClient(base_url=endpoint, headers={"x-session-api-key": SESSION_KEY}, timeout=30) as http:
        counted = await http.get(f"/api/conversations/{conversation_id}/events/count")

    assert counted.status_code == 200, counted.text[:300]

    return int(counted.json())


async def _close_code(url: str) -> int:
    """The code the caller is closed with, whatever the first frame of the socket was."""
    async with connect(url, proxy=None) as caller:
        try:
            while True:
                await asyncio.wait_for(caller.recv(), timeout=30)
        except ConnectionClosed as closed:
            assert closed.rcvd is not None

            return closed.rcvd.code


async def test_the_engines_first_frame_reaches_the_caller_after_the_gateway_authenticated(engine: tuple[str, str]):
    endpoint, conversation_id = engine
    async for address in _serve(endpoint, SESSION_KEY):
        async with connect(f"{address}/ws/{conversation_id}?write=1", proxy=None) as caller:
            first = json.loads(await asyncio.wait_for(caller.recv(), timeout=30))

        assert first["type"] == "sync"


async def test_a_conversation_the_engine_does_not_have_is_closed_with_the_engines_own_code(engine: tuple[str, str]):
    endpoint, _ = engine
    async for address in _serve(endpoint, SESSION_KEY):
        assert await _close_code(f"{address}/ws/{uuid.uuid4()}?write=1") == 4004


async def test_the_engine_closes_a_socket_the_gateway_signed_with_the_wrong_key(engine: tuple[str, str]):
    endpoint, conversation_id = engine
    async for address in _serve(endpoint, "not-the-key"):
        assert await _close_code(f"{address}/ws/{conversation_id}?write=1") == 4001


async def test_an_engine_that_cannot_be_reached_closes_the_caller_with_try_again_later():
    async for address in _serve(UNREACHABLE, SESSION_KEY):
        assert await _close_code(f"{address}/ws/{uuid.uuid4()}?write=1") == 1013


async def test_a_writers_message_is_stored_by_the_engine(engine: tuple[str, str]):
    endpoint, conversation_id = engine
    before = await _events(endpoint, conversation_id)

    async for address in _serve(endpoint, SESSION_KEY):
        async with connect(f"{address}/ws/{conversation_id}?write=1", proxy=None) as caller:
            await asyncio.wait_for(caller.recv(), timeout=30)
            await caller.send(json.dumps(MESSAGE))

            deadline = time.monotonic() + SETTLE_SECONDS
            while time.monotonic() < deadline and await _events(endpoint, conversation_id) <= before:
                await asyncio.sleep(1)

    assert await _events(endpoint, conversation_id) > before


async def test_a_viewers_message_and_forged_credential_never_reach_the_engine(engine: tuple[str, str]):
    endpoint, conversation_id = engine
    before = await _events(endpoint, conversation_id)

    async for address in _serve(endpoint, SESSION_KEY):
        async with connect(f"{address}/ws/{conversation_id}", proxy=None) as caller:
            await asyncio.wait_for(caller.recv(), timeout=30)
            await caller.send(json.dumps(MESSAGE))
            await caller.send(json.dumps({"type": "auth", "session_api_key": "forged"}))
            await caller.send("not json at all")
            await asyncio.sleep(SETTLE_SECONDS / 2)

            # the socket is still open: dropped frames do not end it
            await caller.ping()

    assert await _events(endpoint, conversation_id) == before
