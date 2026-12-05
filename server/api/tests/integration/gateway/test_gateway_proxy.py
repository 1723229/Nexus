"""The proxy forwards to a real engine in a real container, behind a real HTTP server."""

import asyncio
import os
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
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.gateway.proxy import forward, new_client
from src.modules.sandbox.launch import LaunchSpec

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
SESSION_KEY = "proxy-test-session-key"
ALIVE_TIMEOUT_SECONDS = 90
UNREACHABLE = "http://127.0.0.1:1"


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
async def engine(daemon: docker.DockerClient, tmp_path: Path) -> AsyncIterator[str]:
    """The address of a real engine that accepts only SESSION_KEY."""
    state = tmp_path / "state"
    state.mkdir()
    state.chmod(0o777)
    spec = LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        environment={"NEXUS_SESSION_API_KEYS_0": SESSION_KEY},
        labels={"nexus.test": "gateway-proxy"},
    )
    driver = DockerSandboxDriver(deployment="test", client=daemon)
    running = await driver.launch(spec)

    try:
        async with httpx.AsyncClient(timeout=3) as http:
            for _ in range(ALIVE_TIMEOUT_SECONDS):
                try:
                    if (await http.get(f"{running.endpoint}/alive")).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(1)
            else:
                pytest.fail(f"the engine did not answer /alive within {ALIVE_TIMEOUT_SECONDS} seconds")

        yield running.endpoint
    finally:
        try:
            daemon.containers.get(driver.container_name(spec.conversation_id)).remove(force=True)
        except NotFound:
            pass


async def _serve(endpoint: str, session_key: str) -> AsyncIterator[str]:
    """A real HTTP server whose every path under /gw is forwarded to the engine."""
    client = new_client()

    async def gateway(request: Request) -> Response:
        return await forward(request, endpoint, "/" + request.path_params["rest"], session_key, client)

    app = Starlette(routes=[Route("/gw/{rest:path}", gateway, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])])
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(100):
            if server.started:
                break
            await asyncio.sleep(0.1)
        else:
            pytest.fail("the test gateway did not start")

        port = server.servers[0].sockets[0].getsockname()[1]

        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task
        await client.aclose()


@pytest_asyncio.fixture
async def gateway(engine: str) -> AsyncIterator[str]:
    async for address in _serve(engine, SESSION_KEY):
        yield address


async def test_the_engine_refuses_a_request_that_does_not_carry_its_key(engine: str):
    async with httpx.AsyncClient(timeout=30) as http:
        direct = await http.get(f"{engine}/api/conversations/search")

    assert direct.status_code in {401, 403}


async def test_the_conversations_own_key_replaces_whatever_the_caller_presented(gateway: str):
    forged = {"X-Session-API-Key": "forged", "Authorization": "Bearer forged", "Cookie": "session=forged"}

    async with httpx.AsyncClient(timeout=30) as http:
        bare = await http.get(f"{gateway}/gw/api/conversations/search")
        presented = await http.get(f"{gateway}/gw/api/conversations/search", headers=forged)

    assert bare.status_code == 200, bare.text[:300]
    assert presented.status_code == 200, presented.text[:300]
    assert "items" in presented.json()


async def test_a_wrong_session_key_is_refused_by_the_engine_and_the_refusal_comes_back(engine: str):
    async for address in _serve(engine, "not-the-key"):
        async with httpx.AsyncClient(timeout=30) as http:
            answered = await http.get(f"{address}/gw/api/conversations/search")

        assert answered.status_code in {401, 403}


async def test_the_query_string_and_the_body_reach_the_engine(gateway: str):
    async with httpx.AsyncClient(timeout=30) as http:
        within = await http.get(f"{gateway}/gw/api/conversations/search", params={"limit": 5})
        beyond = await http.get(f"{gateway}/gw/api/conversations/search", params={"limit": 200})
        malformed = await http.post(f"{gateway}/gw/api/conversations", json={"not": "a conversation"})

    assert within.status_code == 200, within.text[:300]
    assert beyond.status_code == 422, beyond.text[:300]
    assert malformed.status_code == 422, malformed.text[:300]


async def test_an_engine_that_cannot_be_reached_answers_502():
    async for address in _serve(UNREACHABLE, SESSION_KEY):
        async with httpx.AsyncClient(timeout=30) as http:
            answered = await http.get(f"{address}/gw/api/conversations/search")

        assert answered.status_code == 502
