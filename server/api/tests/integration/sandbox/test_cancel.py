"""Interrupting a running turn: what is left of the command the agent was running."""

import asyncio
import os
import time
import uuid
from pathlib import Path

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.sandbox.launch import LaunchSpec, Mount

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
SESSION_KEY = "cancel-test-session-key"
ALIVE_TIMEOUT_SECONDS = 90
START_TIMEOUT_SECONDS = 120
STOP_TIMEOUT_SECONDS = 60
COUNT_SLEEPERS = "grep -al 'sleep.30[7]' /proc/[0-9]*/cmdline 2>/dev/null | wc -l"


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"{name} is not set; the test model needs it in the environment (.env is git-ignored)")

    return value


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


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    directory = tmp_path / "workspace"
    directory.mkdir()
    directory.chmod(0o777)

    return directory


@pytest.fixture
def spec(workspace: Path) -> LaunchSpec:
    return LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        environment={"NEXUS_SESSION_API_KEYS_0": SESSION_KEY},
        mounts=(Mount(source=str(workspace), target="/workspace"),),
        labels={"nexus.test": "cancel"},
    )


@pytest_asyncio.fixture
async def driver(daemon: docker.DockerClient, spec: LaunchSpec):
    driver = DockerSandboxDriver(deployment="test", client=daemon)
    yield driver

    try:
        daemon.containers.get(driver.container_name(spec.conversation_id)).remove(force=True)
    except NotFound:
        pass


def _sleepers(daemon: docker.DockerClient, driver: DockerSandboxDriver, spec: LaunchSpec) -> int:
    result = daemon.containers.get(driver.container_name(spec.conversation_id)).exec_run(["sh", "-c", COUNT_SLEEPERS])

    return int(result.output.decode().strip() or 0)


async def _wait_alive(http: httpx.AsyncClient) -> None:
    for _ in range(ALIVE_TIMEOUT_SECONDS):
        try:
            if (await http.get("/alive")).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(1)

    pytest.fail(f"the engine did not answer /alive within {ALIVE_TIMEOUT_SECONDS} seconds")


async def _status(http: httpx.AsyncClient, conversation_id: str) -> str:
    response = await http.get(f"/api/conversations/{conversation_id}")
    assert response.status_code == 200, response.text[:500]

    return str(response.json()["execution_status"])


async def test_interrupting_a_turn_leaves_no_running_command(driver, spec, daemon):
    api_key = _required("NEXUS_TEST_LLM_API_KEY")
    model = _required("NEXUS_TEST_LLM_MODEL")
    base_url = _required("NEXUS_TEST_LLM_ANTHROPIC_BASE_URL")
    conversation_id = str(uuid.uuid4())

    running = await driver.launch(spec)
    async with httpx.AsyncClient(base_url=running.endpoint, headers={"x-session-api-key": SESSION_KEY}, timeout=30) as http:
        await _wait_alive(http)

        created = await http.post(
            "/api/conversations",
            json={
                "conversation_id": conversation_id,
                "workspace": {"working_dir": "/workspace"},
                "agent_settings": {"agent_kind": "acp", "acp_server": "claude-code", "acp_model": model},
                "secrets": {
                    "ANTHROPIC_API_KEY": {"kind": "StaticSecret", "value": api_key},
                    "ANTHROPIC_BASE_URL": {"kind": "StaticSecret", "value": base_url},
                },
            },
        )
        assert created.status_code == 201, created.text[:500]

        prompt = (
            "Run exactly this shell command in the foreground and wait for it to finish: "
            'python3 -c "import time; time.sleep(307)"'
        )
        sent = await http.post(
            f"/api/conversations/{conversation_id}/events",
            json={"role": "user", "content": [{"type": "text", "text": prompt}], "run": True},
        )
        assert sent.status_code == 200, sent.text[:500]

        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while _sleepers(daemon, driver, spec) < 1:
            status = await _status(http, conversation_id)
            if status in {"finished", "error", "stuck"} or time.monotonic() > deadline:
                events = await http.get(f"/api/conversations/{conversation_id}/events/search", params={"limit": 100})
                items = events.json().get("items", []) if events.status_code == 200 else []
                kinds = ("ActionEvent", "ObservationEvent", "ConversationErrorEvent")
                text = " ".join(str(item) for item in items if item.get("kind") in kinds)
                wrapped = chr(10).join(text[start : start + 200] for start in range(0, 3000, 200))
                pytest.fail(f"the sleep command never started, status {status!r}:" + chr(10) + wrapped)
            await asyncio.sleep(2)

        interrupted = await http.post(f"/api/conversations/{conversation_id}/interrupt")
        assert interrupted.status_code == 200, interrupted.text[:500]

        deadline = time.monotonic() + STOP_TIMEOUT_SECONDS
        status = await _status(http, conversation_id)
        while status == "running":
            if time.monotonic() > deadline:
                pytest.fail(f"the conversation still runs {STOP_TIMEOUT_SECONDS} seconds after the interrupt")
            await asyncio.sleep(1)
            status = await _status(http, conversation_id)

        await asyncio.sleep(5)
        survivors = _sleepers(daemon, driver, spec)

    assert status == "paused", status
    assert survivors == 1, f"expected the command to outlive the interrupt, found {survivors}"

    await driver.stop(spec.conversation_id)
    with pytest.raises(NotFound):
        daemon.containers.get(driver.container_name(spec.conversation_id))
