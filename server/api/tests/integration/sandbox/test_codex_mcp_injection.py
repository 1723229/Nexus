"""A stdio MCP server supplied in the create request is called by a real codex session."""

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
from src.modules.sandbox.launch import LaunchSpec, Mount

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
SESSION_KEY = "codex-mcp-session-key"
TERMINAL_STATUSES = {"finished", "error", "stuck"}
ALIVE_TIMEOUT_SECONDS = 90
ROUND_TIMEOUT_SECONDS = 240
Q = chr(39)
SERVER = chr(10).join(
    [
        "from mcp.server.mcpserver import MCPServer",
        "",
        "server = MCPServer(" + Q + "sentinel" + Q + ")",
        "",
        "",
        "@server.tool()",
        "def get_sentinel() -> str:",
        "    return " + Q + "__TOKEN__" + Q,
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
def spec(tmp_path: Path, workspace: Path) -> LaunchSpec:
    home = tmp_path / "home"
    home.mkdir()
    home.chmod(0o777)

    return LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        environment={"NEXUS_SESSION_API_KEYS_0": SESSION_KEY, "HOME": str(home)},
        mounts=(
            Mount(source=str(home), target=str(home)),
            Mount(source=str(workspace), target="/workspace"),
        ),
        labels={"nexus.test": "codex-mcp-injection"},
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


async def test_a_stdio_mcp_server_from_the_create_request_is_called_by_codex(driver, spec, workspace):
    api_key = _required("NEXUS_TEST_LLM_API_KEY")
    model = _required("NEXUS_TEST_LLM_MODEL")
    base_url = _required("NEXUS_TEST_LLM_OPENAI_BASE_URL")

    token = f"mcp-token-{uuid.uuid4().hex[:8]}"
    (workspace / "sentinel_server.py").write_text(SERVER.replace("__TOKEN__", token))
    conversation_id = str(uuid.uuid4())
    codex_config = json.dumps({"model": model, "openai_base_url": base_url})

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
                    "acp_server": "codex",
                    "acp_model": model,
                    "mcp_config": {"sentinel": {"command": "python", "args": ["/workspace/sentinel_server.py"]}},
                },
                "secrets": {
                    "OPENAI_API_KEY": {"kind": "StaticSecret", "value": api_key},
                    "OPENAI_BASE_URL": {"kind": "StaticSecret", "value": base_url},
                    "CODEX_CONFIG": {"kind": "StaticSecret", "value": codex_config},
                },
            },
        )
        assert created.status_code == 201, created.text[:500]

        prompt = (
            "Call the get_sentinel tool of the sentinel MCP server. Then run this shell command with SENTINEL replaced "
            "by the exact value the tool returned, and reply DONE: echo SENTINEL > /workspace/mcp.txt"
        )
        sent = await http.post(
            f"/api/conversations/{conversation_id}/events",
            json={"role": "user", "content": [{"type": "text", "text": prompt}], "run": True},
        )
        assert sent.status_code == 200, sent.text[:500]

        status = await _wait_terminal(http, conversation_id)
        if not (workspace / "mcp.txt").exists():
            events = await http.get(f"/api/conversations/{conversation_id}/events/search", params={"limit": 100})
            items = events.json().get("items", []) if events.status_code == 200 else []
            kinds = ("ActionEvent", "ObservationEvent", "ConversationErrorEvent")
            text = " ".join(str(item) for item in items if item.get("kind") in kinds)
            wrapped = chr(10).join(text[start : start + 200] for start in range(0, 3000, 200))
            pytest.fail(f"mcp.txt was not written, status {status!r}, events {events.status_code}:" + chr(10) + wrapped)

    assert status == "finished", status
    assert (workspace / "mcp.txt").read_text().strip() == token
