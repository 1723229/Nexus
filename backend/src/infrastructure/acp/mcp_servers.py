"""Translation of MCP server rows into the ACP objects a session is created with.

Adapted from OpenHands software-agent-sdk (MIT), openhands-sdk/openhands/sdk/agent/acp_agent.py
(``_mcp_config_to_acp_servers``).  Changes: the input is a plain spec built from a database row, and a server
that cannot be passed on is reported with a fixed, secret-free reason instead of being logged, so the caller
can record it as an event.

stdio servers are always passed on; http and sse servers only when the agent advertised that transport.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from acp.schema import EnvVariable, HttpHeader, HttpMcpServer, McpServerStdio, SseMcpServer

from .contracts import AgentFeatures

AcpMcpServer = McpServerStdio | HttpMcpServer | SseMcpServer


@dataclass(frozen=True, slots=True)
class McpServerSpec:
    name: str
    transport: str
    config: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class SkippedServer:
    name: str
    reason: str


def _pairs(value: Any) -> list[tuple[str, str]] | None:
    """Name and value pairs of a mapping; empty when absent; None when it is not a mapping."""
    if value is None:
        return []
    if not isinstance(value, Mapping):
        return None
    return [(str(key), str(item)) for key, item in value.items()]


def _convert(spec: McpServerSpec, features: AgentFeatures) -> AcpMcpServer | str:
    """The ACP server, or the reason it cannot be passed on."""
    config = spec.config
    if spec.transport == "stdio":
        command = config.get("command")
        args = config.get("args")
        env = _pairs(config.get("env"))
        if not isinstance(command, str) or not command:
            return "stdio server has no command"
        if env is None or not (args is None or isinstance(args, list)):
            return "env or args are not in the expected shape"
        return McpServerStdio(
            name=spec.name,
            command=command,
            args=[str(arg) for arg in args or []],
            env=[EnvVariable(name=key, value=value) for key, value in env],
        )
    if spec.transport in ("http", "sse"):
        url = config.get("url")
        headers = _pairs(config.get("headers"))
        if not isinstance(url, str) or not url:
            return "remote server has no url"
        if headers is None:
            return "headers are not in the expected shape"
        header_objects = [HttpHeader(name=key, value=value) for key, value in headers]
        if spec.transport == "http":
            if not features.mcp_http:
                return "the agent does not support http MCP servers"
            return HttpMcpServer(name=spec.name, url=url, headers=header_objects)
        if not features.mcp_sse:
            return "the agent does not support sse MCP servers"
        return SseMcpServer(name=spec.name, url=url, headers=header_objects)
    return "unknown transport"


def to_acp_servers(specs: Sequence[McpServerSpec], features: AgentFeatures) -> tuple[list[AcpMcpServer], list[SkippedServer]]:
    """Split ``specs`` into the servers to pass to the session and those that were left out, with the reason."""
    servers: list[AcpMcpServer] = []
    skipped: list[SkippedServer] = []
    for spec in specs:
        converted = _convert(spec, features)
        if isinstance(converted, str):
            skipped.append(SkippedServer(spec.name, converted))
        else:
            servers.append(converted)
    return servers, skipped
