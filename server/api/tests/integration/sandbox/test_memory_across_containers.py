"""Memory the agent writes in one container reaches the prompt of a new session in a rebuilt container."""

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
SESSION_KEY = "memory-test-session-key"
SECRET_KEY = "memory-test-engine-secret-key"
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
def persistence(tmp_path: Path) -> Path:
    return _writable_dir(tmp_path / "state" / "persistence")


@pytest.fixture
def spec(tmp_path: Path, workspace: Path, persistence: Path) -> LaunchSpec:
    state = persistence.parent
    conversations = _writable_dir(state / "conversations")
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
        labels={"nexus.test": "memory-across-containers"},
    )


@pytest_asyncio.fixture
async def driver(daemon: docker.DockerClient, spec: LaunchSpec):
    driver = DockerSandboxDriver(deployment="test", client=daemon)
    yield driver

    try:
        daemon.containers.get(driver.container_name(spec.conversation_id)).remove(force=True)
    except NotFound:
        pass


def _client(endpoint: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=endpoint, headers={"x-session-api-key": SESSION_KEY}, timeout=30)


async def _wait_alive(http: httpx.AsyncClient) -> None:
    for _ in range(ALIVE_TIMEOUT_SECONDS):
        try:
            if (await http.get("/alive")).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(1)

    pytest.fail(f"the engine did not answer /alive within {ALIVE_TIMEOUT_SECONDS} seconds")


async def _create(http: httpx.AsyncClient, conversation_id: str) -> None:
    created = await http.post(
        "/api/conversations",
        json={
            "conversation_id": conversation_id,
            "workspace": {"working_dir": "/workspace"},
            "agent_settings": {
                "agent_kind": "acp",
                "acp_server": "claude-code",
                "acp_model": _required("NEXUS_TEST_LLM_MODEL"),
                "agent_context": {"load_memory": True},
            },
            "secrets": {
                "ANTHROPIC_API_KEY": {"kind": "StaticSecret", "value": _required("NEXUS_TEST_LLM_API_KEY")},
                "ANTHROPIC_BASE_URL": {"kind": "StaticSecret", "value": _required("NEXUS_TEST_LLM_ANTHROPIC_BASE_URL")},
            },
        },
    )
    assert created.status_code == 201, created.text[:500]


async def _round(http: httpx.AsyncClient, conversation_id: str, text: str) -> str:
    sent = await http.post(
        f"/api/conversations/{conversation_id}/events",
        json={"role": "user", "content": [{"type": "text", "text": text}], "run": True},
    )
    assert sent.status_code == 200, sent.text[:500]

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


async def _diagnose(http: httpx.AsyncClient, conversation_id: str, what: str) -> None:
    events = await http.get(f"/api/conversations/{conversation_id}/events/search", params={"limit": 100})
    items = events.json().get("items", []) if events.status_code == 200 else []
    kinds = ("ActionEvent", "ConversationErrorEvent")
    text = " ".join(str(item) for item in items if item.get("kind") in kinds)
    wrapped = chr(10).join(text[start : start + 200] for start in range(0, 2400, 200))
    pytest.fail(f"{what}; events {events.status_code}:" + chr(10) + wrapped)


async def test_memory_written_in_one_container_is_in_the_prompt_of_the_next(driver, spec, workspace, persistence):
    codeword = f"memory-codeword-{uuid.uuid4().hex[:8]}"
    memory_file = persistence / "memory" / "MEMORY.md"

    first = await driver.launch(spec)
    first_conversation = str(uuid.uuid4())
    async with _client(first.endpoint) as http:
        await _wait_alive(http)
        await _create(http, first_conversation)
        write = f"Run this shell command, then reply DONE: mkdir -p {persistence}/memory && echo {codeword} > {memory_file}"
        status = await _round(http, first_conversation, write)
        assert status == "finished", status

    assert memory_file.exists(), "the agent did not write the memory index"
    assert codeword in memory_file.read_text()

    await driver.stop(spec.conversation_id)
    second = await driver.launch(spec)
    assert second.container_id != first.container_id

    second_conversation = str(uuid.uuid4())
    async with _client(second.endpoint) as http:
        await _wait_alive(http)
        await _create(http, second_conversation)
        read = (
            "Do not read any files. Your MEMORY_CONTEXT holds a codeword that starts with memory-codeword. "
            "Run this shell command with CODEWORD replaced by that exact codeword, then reply DONE: "
            "echo CODEWORD > /workspace/seen.txt"
        )
        status = await _round(http, second_conversation, read)
        seen = workspace / "seen.txt"
        if not seen.exists():
            await _diagnose(http, second_conversation, f"seen.txt was not written, status {status!r}")

    assert seen.read_text().strip() == codeword
