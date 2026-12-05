"""The engine's own answer about a conversation, asked of a real engine in a real container."""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.conversation.engine_status import EngineStatusError, engine_status
from src.modules.sandbox.launch import LaunchSpec

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
SESSION_KEY = "engine-status-test-key"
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
async def engine(daemon: docker.DockerClient) -> AsyncIterator[str]:
    """The address of a real engine that accepts only SESSION_KEY."""
    spec = LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        environment={"NEXUS_SESSION_API_KEYS_0": SESSION_KEY},
        labels={"nexus.test": "engine-status"},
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


async def test_a_conversation_the_engine_has_never_seen_answers_none(engine: str):
    async with httpx.AsyncClient(timeout=30) as http:
        status = await engine_status(http, engine, SESSION_KEY, str(uuid.uuid4()))

    assert status is None


async def test_a_wrong_key_is_an_error_and_not_a_missing_conversation(engine: str):
    async with httpx.AsyncClient(timeout=30) as http:
        with pytest.raises(EngineStatusError) as raised:
            await engine_status(http, engine, "not-the-key", str(uuid.uuid4()))

    assert SESSION_KEY not in str(raised.value)
    assert "not-the-key" not in str(raised.value)


async def test_an_engine_that_cannot_be_reached_is_an_error():
    async with httpx.AsyncClient(timeout=30) as http:
        with pytest.raises(EngineStatusError):
            await engine_status(http, UNREACHABLE, SESSION_KEY, str(uuid.uuid4()))
