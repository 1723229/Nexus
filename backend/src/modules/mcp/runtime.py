"""Small MCP JSON-RPC runtime for configured servers.

The runtime intentionally keeps transport details behind three operations used by
the API: initialize, list tools, and call a tool.  A fresh
connection is used for each operation so a failed or abandoned request cannot
leak a child process into a later user request.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx

from ...infrastructure.acp.local import LocalRuntime
from ...infrastructure.config.settings import get_settings
from .policy import allowed_stdio_commands


class MCPRuntimeError(RuntimeError):
    """A safe, user-facing MCP runtime failure."""


class MCPRuntime:
    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        output_limit: int = 256 * 1024,
        allowed_commands: Collection[str] | None = None,
    ) -> None:
        self.timeout_seconds = max(0.1, timeout_seconds)
        self.output_limit = max(1024, output_limit)
        self._allowed_commands = allowed_commands

    def _allowed(self) -> Collection[str]:
        """The stdio commands this host may run: the ones given, else those MCP_STDIO_COMMANDS lists."""
        if self._allowed_commands is not None:
            return self._allowed_commands
        return allowed_stdio_commands(get_settings().MCP_STDIO_COMMANDS)

    async def validate(self, server: Mapping[str, Any]) -> dict[str, Any]:
        try:
            initialized = await self._request(server, "initialize", self._initialize_params(server))
            return {
                "status": "connected",
                "valid": True,
                "protocolVersion": initialized.get("protocolVersion"),
                "serverInfo": initialized.get("serverInfo") or {},
                "capabilities": initialized.get("capabilities") or {},
                "error": None,
            }
        except Exception as error:
            return {
                "status": "error",
                "valid": False,
                "protocolVersion": None,
                "serverInfo": {},
                "capabilities": {},
                "error": self._safe_error(error),
            }

    async def list_tools(self, server: Mapping[str, Any]) -> list[dict[str, Any]]:
        response = (
            await self._request_sequence(server, [("initialize", self._initialize_params(server)), ("tools/list", {})])
        )[-1]
        tools = response.get("tools", [])
        if not isinstance(tools, list):
            raise MCPRuntimeError("MCP tools response was invalid")
        return [item for item in tools if isinstance(item, dict)]

    async def call_tool(self, server: Mapping[str, Any], name: str, arguments: Mapping[str, Any] | None) -> dict[str, Any]:
        response = (
            await self._request_sequence(
                server,
                [
                    ("initialize", self._initialize_params(server)),
                    ("tools/call", {"name": name, "arguments": dict(arguments or {})}),
                ],
            )
        )[-1]
        encoded = json.dumps(response, ensure_ascii=False, default=str)
        if len(encoded.encode()) > self.output_limit:
            raise MCPRuntimeError("MCP tool output exceeded the configured limit")
        return response

    async def _request(self, server: Mapping[str, Any], method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        return (await self._request_sequence(server, [(method, params)]))[0]

    async def _request_sequence(
        self, server: Mapping[str, Any], requests: list[tuple[str, Mapping[str, Any]]]
    ) -> list[dict[str, Any]]:
        transport = str(server.get("transport", "")).lower()
        if transport == "stdio":
            return await self._stdio_sequence(server, requests)
        if transport == "sse":
            return await self._sse_sequence(server, requests)
        if transport == "http":
            return [await self._http_request(server, method, params) for method, params in requests]
        raise MCPRuntimeError("Unsupported MCP transport")

    async def _stdio_request(self, server: Mapping[str, Any], method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        return (await self._stdio_sequence(server, [(method, params)]))[0]

    async def _stdio_sequence(
        self, server: Mapping[str, Any], requests: list[tuple[str, Mapping[str, Any]]]
    ) -> list[dict[str, Any]]:
        config = self._config(server)
        command = config.get("command") or server.get("endpoint")
        if not isinstance(command, str) or not command:
            raise MCPRuntimeError("MCP stdio command is not configured")
        args = config.get("args", [])
        if not isinstance(args, list) or any(not isinstance(value, str) for value in args):
            raise MCPRuntimeError("MCP stdio arguments are invalid")
        if command not in self._allowed():
            raise MCPRuntimeError("This MCP stdio command is not allowed on this server")
        configured_env = config.get("env", {})
        env = {str(key): str(value) for key, value in configured_env.items()} if isinstance(configured_env, Mapping) else {}
        try:
            transport = await LocalRuntime().launch([command, *args], env, Path.cwd())
        except OSError as error:
            raise MCPRuntimeError("MCP stdio command could not be started") from error
        try:
            results: list[dict[str, Any]] = []
            for request_id, (method, params) in enumerate(requests, start=1):
                request = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": dict(params)}
                transport.writer.write((json.dumps(request) + "\n").encode())
                await asyncio.wait_for(transport.writer.drain(), timeout=self.timeout_seconds)
                while True:
                    line = await asyncio.wait_for(transport.reader.readline(), timeout=self.timeout_seconds)
                    if not line:
                        raise MCPRuntimeError("MCP stdio process closed before a response")
                    if len(line) > self.output_limit:
                        raise MCPRuntimeError("MCP response exceeded the configured limit")
                    try:
                        response = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(response, dict) or response.get("id") != request_id:
                        continue
                    if "error" in response:
                        raise MCPRuntimeError("MCP request failed")
                    result = response.get("result")
                    if not isinstance(result, dict):
                        raise MCPRuntimeError("MCP response was invalid")
                    results.append(result)
                    break
                if method == "initialize":
                    transport.writer.write(
                        (json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n").encode()
                    )
                    await asyncio.wait_for(transport.writer.drain(), timeout=self.timeout_seconds)
            return results
        except TimeoutError as error:
            raise MCPRuntimeError("MCP request timed out") from error
        finally:
            await transport.close(grace=1.0)

    async def _http_request(self, server: Mapping[str, Any], method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        config = self._config(server)
        endpoint = config.get("url") or server.get("endpoint")
        if not isinstance(endpoint, str) or not endpoint:
            raise MCPRuntimeError("MCP HTTP endpoint is not configured")
        configured_headers = config.get("headers", {})
        headers = (
            {str(key): str(value) for key, value in configured_headers.items()}
            if isinstance(configured_headers, Mapping)
            else {}
        )
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": dict(params)}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, follow_redirects=False) as client:
                response = await client.post(endpoint, json=body, headers=headers)
            if response.status_code >= 400:
                raise MCPRuntimeError("MCP HTTP request failed")
            if len(response.content) > self.output_limit:
                raise MCPRuntimeError("MCP response exceeded the configured limit")
            payload = self._decode_http_payload(response)
            if "error" in payload:
                raise MCPRuntimeError("MCP request failed")
            result = payload.get("result")
            if not isinstance(result, dict):
                raise MCPRuntimeError("MCP response was invalid")
            return result
        except httpx.HTTPError as error:
            raise MCPRuntimeError("MCP HTTP request failed") from error

    async def _sse_sequence(
        self, server: Mapping[str, Any], requests: list[tuple[str, Mapping[str, Any]]]
    ) -> list[dict[str, Any]]:
        config = self._config(server)
        endpoint = config.get("url") or server.get("endpoint")
        if not isinstance(endpoint, str) or not endpoint:
            raise MCPRuntimeError("MCP SSE endpoint is not configured")
        configured_headers = config.get("headers", {})
        headers = (
            {str(key): str(value) for key, value in configured_headers.items()}
            if isinstance(configured_headers, Mapping)
            else {}
        )
        headers.setdefault("Accept", "text/event-stream")
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, follow_redirects=False) as client:
                message_endpoint = await self._sse_message_endpoint(client, endpoint, headers)
                results: list[dict[str, Any]] = []
                for request_id, (method, params) in enumerate(requests, start=1):
                    body = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": dict(params)}
                    response = await client.post(
                        message_endpoint,
                        json=body,
                        headers={
                            **headers,
                            "Accept": "application/json, text/event-stream",
                            "Content-Type": "application/json",
                        },
                    )
                    if response.status_code >= 400:
                        raise MCPRuntimeError("MCP SSE request failed")
                    if method == "notifications/initialized":
                        continue
                    if len(response.content) > self.output_limit:
                        raise MCPRuntimeError("MCP response exceeded the configured limit")
                    payload = self._decode_http_payload(response)
                    if "error" in payload:
                        raise MCPRuntimeError("MCP request failed")
                    result = payload.get("result")
                    if not isinstance(result, dict):
                        raise MCPRuntimeError("MCP response was invalid")
                    results.append(result)
                    if method == "initialize":
                        notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
                        await client.post(
                            message_endpoint,
                            json=notification,
                            headers={
                                **headers,
                                "Accept": "application/json, text/event-stream",
                                "Content-Type": "application/json",
                            },
                        )
                return results
        except httpx.HTTPError as error:
            raise MCPRuntimeError("MCP SSE request failed") from error

    async def _sse_message_endpoint(self, client: httpx.AsyncClient, endpoint: str, headers: Mapping[str, str]) -> str:
        try:
            async with client.stream("GET", endpoint, headers=headers) as response:
                if response.status_code >= 400:
                    raise MCPRuntimeError("MCP SSE endpoint failed")
                event_name = ""
                async for line in response.aiter_lines():
                    if line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:") and event_name == "endpoint":
                        target = line[5:].strip()
                        if not target:
                            raise MCPRuntimeError("MCP SSE endpoint was empty")
                        return urljoin(endpoint, target)
        except httpx.HTTPError as error:
            raise MCPRuntimeError("MCP SSE endpoint failed") from error
        raise MCPRuntimeError("MCP SSE endpoint did not provide a message endpoint")

    @staticmethod
    def _decode_http_payload(response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
            if isinstance(payload, dict):
                return payload
        except ValueError:
            pass
        for line in response.text.splitlines():
            if line.startswith("data:"):
                try:
                    payload = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if isinstance(payload, dict):
                    return payload
        raise MCPRuntimeError("MCP response was not JSON")

    @staticmethod
    def _config(server: Mapping[str, Any]) -> Mapping[str, Any]:
        config = server.get("config", {})
        return config if isinstance(config, Mapping) else {}

    @staticmethod
    def _initialize_params(server: Mapping[str, Any]) -> dict[str, Any]:
        config = MCPRuntime._config(server)
        return {
            "protocolVersion": str(config.get("protocol_version", "2024-11-05")),
            "capabilities": {},
            "clientInfo": {"name": "fastapi-boilerplate", "version": "1.0"},
        }

    @staticmethod
    def _safe_error(error: Exception) -> str:
        if isinstance(error, MCPRuntimeError):
            return str(error)
        return f"MCP runtime error ({type(error).__name__})"
