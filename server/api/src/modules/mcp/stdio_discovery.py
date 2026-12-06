"""Run the MCP initialization and tools/list exchange inside a disposable sandbox."""

import asyncio
import json
from pathlib import Path

import docker
from docker.errors import DockerException
from requests.exceptions import RequestException, Timeout

from .schemas import McpTestFailure, McpTestResponse, McpTestSuccess


def _discover(image: str, command: list[str], env: dict[str, str], timeout: float) -> McpTestResponse:
    client = docker.from_env(timeout=timeout)
    try:
        script = Path(__file__).with_name("stdio_handshake.py").read_text(encoding="utf8")
        container = client.containers.create(
            image,
            entrypoint=["python", "-I", "-c", script],
            command=command,
            environment={"NEXUS_PROBE_ENV": json.dumps(env)},
            network_mode="none",
            read_only=True,
            user="10001:10001",
            tmpfs={"/tmp": "rw,nosuid,nodev,size=64m"},
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            mem_limit="256m",
            nano_cpus=500_000_000,
            pids_limit=64,
            log_config=docker.types.LogConfig(type="json-file", config={"max-size": "128k", "max-file": "1"}),
        )
        try:
            container.start()
            if container.wait(timeout=timeout)["StatusCode"] == 0:
                names = json.loads(container.logs(stderr=False, tail=1))
                if isinstance(names, list) and all(isinstance(n, str) and len(n) <= 128 for n in names):
                    return McpTestSuccess(tools=names)
            return McpTestFailure(
                error="The sandbox could not complete MCP initialization and tool discovery.", error_kind="connection"
            )
        finally:
            container.remove(force=True, v=True)
    finally:
        client.close()


async def discover(image: str, config: dict, env: dict[str, str], timeout: float) -> McpTestResponse:
    try:
        return await asyncio.to_thread(_discover, image, [config["command"], *config.get("args", [])], env, timeout)
    except Timeout:
        return McpTestFailure(error="Sandbox discovery timed out.", error_kind="timeout")
    except (DockerException, RequestException, ValueError, OSError):
        return McpTestFailure(error="The sandbox or its tool discovery response was unavailable.", error_kind="connection")
