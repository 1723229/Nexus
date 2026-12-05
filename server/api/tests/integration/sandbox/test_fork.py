"""A fork of an ACP conversation still knows what the source conversation was told."""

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
SESSION_KEY = "fork-test-session-key"
SECRET_KEY = "fork-test-engine-secret-key"
TERMINAL_STATUSES = {"finished", "error", "stuck"}
ALIVE_TIMEOUT_SECONDS = 90
ROUND_TIMEOUT_SECONDS = 240


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"{name} is not set; the test model needs it in the environment (.env is git-ignored)")

    return value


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


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return _writable_dir(tmp_path / "workspace")


@pytest.fixture
def spec(tmp_path: Path, workspace: Path) -> LaunchSpec:
    state = _writable_dir(tmp_path / "state")
    conversations = _writable_dir(state / "conversations")
    persistence = _writable_dir(state / "persistence")
    home = _writable_dir(state / "home")

    return LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        environment={
            "NEXUS_SESSION_API_KEYS_0": SESSION_KEY,
            "NEXUS_SECRET_KEY": SECRET_KEY,
            "NEXUS_CONVERSATIONS_PATH": str(conversations),
            "NEXUS_PERSISTENCE_DIR": str(persistence),
            "HOME": str(home),
        },
        mounts=(
            Mount(source=str(state), target=str(state)),
            Mount(source=str(workspace), target="/workspace"),
        ),
        labels={"nexus.test": "fork"},
    )


@pytest_asyncio.fixture
async def driver(daemon: docker.DockerClient, spec: LaunchSpec):
    driver = DockerSandboxDriver(deployment="test", client=daemon)
    yield driver

    try:
        daemon.containers.get(driver.container_name(spec.conversation_id)).remove(force=True)
    except NotFound:
        pass


async def _wait_alive(http: httpx.AsyncClient) -> None:
    for _ in range(ALIVE_TIMEOUT_SECONDS):
        try:
            if (await http.get("/alive")).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(1)

    pytest.fail(f"the engine did not answer /alive within {ALIVE_TIMEOUT_SECONDS} seconds")


async def _round(http: httpx.AsyncClient, conversation_id: str, text: str) -> str:
    sent = await http.post(
        f"/api/conversations/{conversation_id}/events",
        json={"role": "user", "content": [{"type": "text", "text": text}], "run": True},
    )
    assert sent.status_code == 200, sent.text[:500]

    await asyncio.sleep(5)
    deadline = time.monotonic() + ROUND_TIMEOUT_SECONDS
    status = None
    while time.monotonic() < deadline:
        response = await http.get(f"/api/conversations/{conversation_id}")
        assert response.status_code == 200, response.text[:500]
        status = str(response.json()["execution_status"])
        if status in TERMINAL_STATUSES:
            return status
        await asyncio.sleep(2)

    pytest.fail(f"the round did not finish within {ROUND_TIMEOUT_SECONDS} seconds, last status {status!r}")


async def test_a_fork_knows_what_the_source_was_told(driver, spec, workspace):
    api_key = _required("NEXUS_TEST_LLM_API_KEY")
    model = _required("NEXUS_TEST_LLM_MODEL")
    base_url = _required("NEXUS_TEST_LLM_ANTHROPIC_BASE_URL")

    codeword = f"fork-codeword-{uuid.uuid4().hex[:8]}"
    source_id = str(uuid.uuid4())
    fork_id = str(uuid.uuid4())

    running = await driver.launch(spec)
    async with httpx.AsyncClient(base_url=running.endpoint, headers={"x-session-api-key": SESSION_KEY}, timeout=60) as http:
        await _wait_alive(http)
        created = await http.post(
            "/api/conversations",
            json={
                "conversation_id": source_id,
                "workspace": {"working_dir": "/workspace"},
                "agent_settings": {"agent_kind": "acp", "acp_server": "claude-code", "acp_model": model},
                "secrets": {
                    "ANTHROPIC_API_KEY": {"kind": "StaticSecret", "value": api_key},
                    "ANTHROPIC_BASE_URL": {"kind": "StaticSecret", "value": base_url},
                },
            },
        )
        assert created.status_code == 201, created.text[:500]

        status = await _round(http, source_id, f"Remember this codeword for later: {codeword}. Reply with the single word OK.")
        assert status == "finished", status

        forked = await http.post(f"/api/conversations/{source_id}/fork", json={"id": fork_id})
        assert forked.status_code == 201, forked.text[:500]

        ask = (
            "Run this shell command with CODEWORD replaced by the codeword I gave you earlier, then reply DONE: "
            "echo CODEWORD > /workspace/fork.txt"
        )
        status = await _round(http, fork_id, ask)
        target = workspace / "fork.txt"
        if not target.exists():
            events = await http.get(f"/api/conversations/{fork_id}/events/search", params={"limit": 100})
            items = events.json().get("items", []) if events.status_code == 200 else []
            kinds = ("ActionEvent", "ConversationErrorEvent", "MessageEvent")
            text = " ".join(str(item) for item in items if item.get("kind") in kinds)
            wrapped = chr(10).join(text[start : start + 200] for start in range(0, 3000, 200))
            pytest.fail(f"fork.txt was not written, status {status!r}, events {events.status_code}:" + chr(10) + wrapped)

    assert target.read_text().strip() == codeword
