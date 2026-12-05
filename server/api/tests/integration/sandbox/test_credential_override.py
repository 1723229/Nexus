"""Model credentials: a personal key in the create request wins over the container default; without one the default is used."""

import asyncio
import os
import time
import uuid
from pathlib import Path

import docker
import httpx
import pytest
from docker.errors import ImageNotFound, NotFound

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.sandbox.launch import LaunchSpec, Mount

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
SESSION_KEY = "override-test-session-key"
TERMINAL_STATUSES = {"finished", "error", "stuck"}
ALIVE_TIMEOUT_SECONDS = 90
ROUND_TIMEOUT_SECONDS = 240
INVALID_KEY = "invalid-key-for-the-override-test"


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


async def _round(daemon: docker.DockerClient, tmp_path: Path, default_key: str, personal_key: str | None) -> tuple[str, Path]:
    workspace = tmp_path / uuid.uuid4().hex
    workspace.mkdir()
    workspace.chmod(0o777)
    base_url = _required("NEXUS_TEST_LLM_ANTHROPIC_BASE_URL")
    spec = LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        environment={
            "NEXUS_SESSION_API_KEYS_0": SESSION_KEY,
            "ANTHROPIC_API_KEY": default_key,
            "ANTHROPIC_BASE_URL": base_url,
        },
        mounts=(Mount(source=str(workspace), target="/workspace"),),
        labels={"nexus.test": "credential-override"},
    )
    driver = DockerSandboxDriver(deployment="test", client=daemon)
    conversation_id = str(uuid.uuid4())
    secrets = {}
    if personal_key is not None:
        secrets["ANTHROPIC_API_KEY"] = {"kind": "StaticSecret", "value": personal_key}

    try:
        running = await driver.launch(spec)
        async with httpx.AsyncClient(base_url=running.endpoint, headers={"x-session-api-key": SESSION_KEY}, timeout=30) as http:
            await _wait_alive(http)
            created = await http.post(
                "/api/conversations",
                json={
                    "conversation_id": conversation_id,
                    "workspace": {"working_dir": "/workspace"},
                    "agent_settings": {
                        "agent_kind": "acp",
                        "acp_server": "claude-code",
                        "acp_model": _required("NEXUS_TEST_LLM_MODEL"),
                    },
                    "secrets": secrets,
                },
            )
            assert created.status_code == 201, created.text[:500]
            prompt = "Run exactly this shell command and then reply DONE: echo chosen > /workspace/out.txt"
            sent = await http.post(
                f"/api/conversations/{conversation_id}/events",
                json={"role": "user", "content": [{"type": "text", "text": prompt}], "run": True},
            )
            assert sent.status_code == 200, sent.text[:500]
            status = await _wait_terminal(http, conversation_id)
    finally:
        try:
            daemon.containers.get(driver.container_name(spec.conversation_id)).remove(force=True)
        except NotFound:
            pass

    return status, workspace / "out.txt"


async def test_the_container_default_key_is_used_when_there_is_no_personal_key(daemon, tmp_path):
    status, out = await _round(daemon, tmp_path, _required("NEXUS_TEST_LLM_API_KEY"), None)

    assert status == "finished", status
    assert out.read_text().strip() == "chosen"


async def test_an_invalid_default_key_alone_fails(daemon, tmp_path):
    status, out = await _round(daemon, tmp_path, INVALID_KEY, None)

    assert status == "error", status
    assert not out.exists()


async def test_a_personal_key_wins_over_an_invalid_default_key(daemon, tmp_path):
    status, out = await _round(daemon, tmp_path, INVALID_KEY, _required("NEXUS_TEST_LLM_API_KEY"))

    assert status == "finished", status
    assert out.read_text().strip() == "chosen"
