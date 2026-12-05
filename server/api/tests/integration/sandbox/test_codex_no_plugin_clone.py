"""A codex conversation must not download codex's plugin repository into its own home.

Codex syncs a catalogue of plugins on startup. Every conversation has a home of its own on the data volume, so
every conversation paid for a copy of it, about 200 MB each and a fetch from the internet, and Nexus uses none
of those plugins. The settings file written into the home turns the feature off. The control run proves the check can fail:
without the file, the same real codex starts the sync in the same home.
"""

import asyncio
import json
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
from src.modules.conversation.launch import CODEX_SETTINGS, keep_codex_plugins_off
from src.modules.sandbox.launch import LaunchSpec, Mount

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
SESSION_KEY = "codex-plugin-session-key"
SECRET_KEY = "codex-plugin-engine-secret-key"
TERMINAL_STATUSES = {"finished", "error", "stuck"}
ALIVE_TIMEOUT_SECONDS = 90
ROUND_TIMEOUT_SECONDS = 240
WATCH_SECONDS = 75
"""How long the home is watched after the round; the control starts its sync well inside this."""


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
        pytest.fail(f"{IMAGE} is not built on this host; run deploy/images/sandbox/build.sh from the repository root")

    return client


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "state" / "home"


@pytest.fixture
def spec(tmp_path: Path, home: Path) -> LaunchSpec:
    workspace = _writable_dir(tmp_path / "workspace")
    state = _writable_dir(tmp_path / "state")
    conversations = _writable_dir(state / "conversations")
    persistence = _writable_dir(state / "persistence")
    _writable_dir(home)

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
        labels={"nexus.test": "codex-plugin-clone"},
    )


@pytest_asyncio.fixture
async def driver(daemon: docker.DockerClient, spec: LaunchSpec):
    driver = DockerSandboxDriver(deployment=f"test-codex-plugins-{uuid.uuid4().hex}", client=daemon)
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


async def _wait_terminal(http: httpx.AsyncClient, conversation_id: str) -> str:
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


def _sync_started(home: Path) -> bool:
    scratch = home / ".codex" / ".tmp"

    return scratch.is_dir() and any(scratch.iterdir())


async def _round(driver: DockerSandboxDriver, spec: LaunchSpec, secrets: dict[str, str], model: str) -> str:
    running = await driver.launch(spec)
    conversation_id = str(uuid.uuid4())
    async with httpx.AsyncClient(base_url=running.endpoint, headers={"x-session-api-key": SESSION_KEY}, timeout=30) as http:
        await _wait_alive(http)
        created = await http.post(
            "/api/conversations",
            json={
                "conversation_id": conversation_id,
                "workspace": {"working_dir": "/workspace"},
                "agent_settings": {"agent_kind": "acp", "acp_server": "codex", "acp_model": model},
                "secrets": {name: {"kind": "StaticSecret", "value": value} for name, value in secrets.items()},
            },
        )
        assert created.status_code == 201, created.text[:500]
        sent = await http.post(
            f"/api/conversations/{conversation_id}/events",
            json={"role": "user", "content": [{"type": "text", "text": "Reply with the single word DONE."}], "run": True},
        )
        assert sent.status_code == 200, sent.text[:500]

        return await _wait_terminal(http, conversation_id)


async def _watch(home: Path) -> bool:
    deadline = time.monotonic() + WATCH_SECONDS
    while time.monotonic() < deadline:
        if _sync_started(home):
            return True
        await asyncio.sleep(2)

    return False


def _secrets() -> tuple[dict[str, str], str]:
    api_key = _required("NEXUS_TEST_LLM_API_KEY")
    model = _required("NEXUS_TEST_LLM_MODEL")
    base_url = _required("NEXUS_TEST_LLM_OPENAI_BASE_URL")
    settings = {"model": model, "openai_base_url": base_url}

    return {"OPENAI_API_KEY": api_key, "OPENAI_BASE_URL": base_url, "CODEX_CONFIG": json.dumps(settings)}, model


async def test_without_the_file_codex_starts_fetching_its_plugins_into_the_conversations_home(driver, spec, home):
    secrets, model = _secrets()

    status = await _round(driver, spec, secrets, model)

    assert status == "finished", status
    assert await _watch(home), "the control never started the plugin sync, so the check below proves nothing"


async def test_with_the_file_written_by_launch_codex_does_not(driver, spec, home):
    secrets, model = _secrets()
    assert keep_codex_plugins_off(home)
    assert (home / ".codex" / "config.toml").read_text() == CODEX_SETTINGS

    status = await _round(driver, spec, secrets, model)

    assert status == "finished", status
    assert not await _watch(home), (
        f"codex still fetched its plugins: {sorted(p.name for p in (home / '.codex' / '.tmp').iterdir())}"
    )
