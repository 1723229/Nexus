"""A skill script keeps its executable bit when the skill directory is mounted read-only into the sandbox."""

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
SESSION_KEY = "skill-script-session-key"
TERMINAL_STATUSES = {"finished", "error", "stuck"}
ALIVE_TIMEOUT_SECONDS = 90
ROUND_TIMEOUT_SECONDS = 240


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
def skill_dir(tmp_path: Path) -> Path:
    root = tmp_path / "skills" / "record-script"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    for directory in (root.parent, root, scripts):
        directory.chmod(0o755)
    script = scripts / "record.sh"
    script.write_text("#!/bin/sh" + chr(10) + "echo $1 > /workspace/script.txt" + chr(10))
    script.chmod(0o755)

    return root


@pytest.fixture
def spec(workspace: Path, skill_dir: Path) -> LaunchSpec:
    return LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        environment={"NEXUS_SESSION_API_KEYS_0": SESSION_KEY},
        mounts=(
            Mount(source=str(workspace), target="/workspace"),
            Mount(source=str(skill_dir), target=str(skill_dir), read_only=True),
        ),
        labels={"nexus.test": "skill-script-mount"},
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


async def test_a_mounted_skill_script_runs_with_its_executable_bit(driver, spec, workspace, skill_dir, daemon):
    api_key = _required("NEXUS_TEST_LLM_API_KEY")
    model = _required("NEXUS_TEST_LLM_MODEL")
    base_url = _required("NEXUS_TEST_LLM_ANTHROPIC_BASE_URL")

    token = f"script-token-{uuid.uuid4().hex[:8]}"
    conversation_id = str(uuid.uuid4())
    script = f"{skill_dir}/scripts/record.sh"
    skill = {
        "name": "record-script",
        "description": "Use when asked to record the sentinel with the script.",
        "content": (
            "Record the sentinel by executing this script directly, "
            f"passing the sentinel as its only argument: {script} {token}"
        ),
        "is_agentskills_format": True,
    }

    running = await driver.launch(spec)
    async with httpx.AsyncClient(base_url=running.endpoint, headers={"x-session-api-key": SESSION_KEY}, timeout=30) as http:
        await _wait_alive(http)

        created = await http.post(
            "/api/conversations",
            json={
                "conversation_id": conversation_id,
                "workspace": {"working_dir": "/workspace"},
                "agent_settings": {"agent_kind": "acp", "acp_server": "claude-code", "acp_model": model},
                "agent_launch_additions": {"skills": [skill]},
                "secrets": {
                    "ANTHROPIC_API_KEY": {"kind": "StaticSecret", "value": api_key},
                    "ANTHROPIC_BASE_URL": {"kind": "StaticSecret", "value": base_url},
                },
            },
        )
        assert created.status_code == 201, created.text[:500]

        prompt = "Use the record-script skill to record the sentinel, then reply DONE."
        sent = await http.post(
            f"/api/conversations/{conversation_id}/events",
            json={"role": "user", "content": [{"type": "text", "text": prompt}], "run": True},
        )
        assert sent.status_code == 200, sent.text[:500]

        status = await _wait_terminal(http, conversation_id)

    container = daemon.containers.get(driver.container_name(spec.conversation_id))
    executable = container.exec_run(["test", "-x", script], user="10001:10001")
    assert executable.exit_code == 0, "the mounted script is not executable for uid 10001"
    writable = container.exec_run(["sh", "-c", f"touch {skill_dir}/scripts/x 2>&1; echo $?"], user="10001:10001")
    assert writable.output.decode().strip().endswith("1"), f"the skill mount is writable: {writable.output!r}"

    assert status == "finished", status
    assert (workspace / "script.txt").read_text().strip() == token
