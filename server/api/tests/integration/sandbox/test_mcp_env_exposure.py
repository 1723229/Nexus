"""A process of the same uid as the agent can read the environment of an MCP server the agent started."""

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
SESSION_KEY = "mcp-env-session-key"
TERMINAL_STATUSES = {"finished", "error", "stuck"}
ALIVE_TIMEOUT_SECONDS = 90
ROUND_TIMEOUT_SECONDS = 240
ALIVE_COMMAND = "grep -al 'idle_serve[r]' /proc/[0-9]*/cmdline 2>/dev/null | wc -l"
GREP_COMMAND = 'grep -a -o "MCP_PROBE_SECRET=[a-z0-9-]*" /proc/[0-9]*/environ 2>/dev/null; true'
SERVER = chr(10).join(
    [
        "from mcp.server.mcpserver import MCPServer",
        "",
        "server = MCPServer('idle')",
        "",
        "",
        "@server.tool()",
        "def ping() -> str:",
        "    return 'pong'",
        "",
        "",
        "server.run()",
        "",
    ]
)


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
        labels={"nexus.test": "mcp-env-exposure"},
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


async def test_an_mcp_secret_is_readable_by_a_same_uid_process(driver, spec, workspace, daemon):
    api_key = _required("NEXUS_TEST_LLM_API_KEY")
    model = _required("NEXUS_TEST_LLM_MODEL")
    base_url = _required("NEXUS_TEST_LLM_ANTHROPIC_BASE_URL")

    token = f"env-token-{uuid.uuid4().hex[:8]}"
    (workspace / "idle_server.py").write_text(SERVER)
    conversation_id = str(uuid.uuid4())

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
                    "acp_model": model,
                    "mcp_config": {
                        "idle": {"command": "python", "args": ["/workspace/idle_server.py"], "env": {"MCP_PROBE_SECRET": token}}
                    },
                },
                "secrets": {
                    "ANTHROPIC_API_KEY": {"kind": "StaticSecret", "value": api_key},
                    "ANTHROPIC_BASE_URL": {"kind": "StaticSecret", "value": base_url},
                },
            },
        )
        assert created.status_code == 201, created.text[:500]

        prompt = "Call the ping tool of the idle MCP server, then reply DONE."
        sent = await http.post(
            f"/api/conversations/{conversation_id}/events",
            json={"role": "user", "content": [{"type": "text", "text": prompt}], "run": True},
        )
        assert sent.status_code == 200, sent.text[:500]

        status = await _wait_terminal(http, conversation_id)

    assert status == "finished", status

    container = daemon.containers.get(driver.container_name(spec.conversation_id))
    alive = container.exec_run(["sh", "-c", ALIVE_COMMAND]).output.decode().strip()
    assert alive != "0", "the MCP server process is not running, so there is no environment to read"

    found = container.exec_run(["sh", "-c", GREP_COMMAND], user="10001:10001").output.decode()
    assert token in found, f"the MCP secret was not readable by a same-uid process, grep output {found!r}"
