"""The MCP connection test against real MCP servers on this machine, over both HTTP transports."""

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
import uvicorn
from mcp.server.mcpserver import MCPServer

from src.modules.mcp.probe import probe
from src.modules.mcp.schemas import McpTestFailure, McpTestServer, McpTestSuccess

START_SECONDS = 20


def plain_client(
    headers: dict[str, str] | None = None, timeout: httpx2.Timeout | None = None, auth: httpx2.Auth | None = None
) -> httpx2.AsyncClient:
    """A client with no address check: the servers here are on this machine, which the guarded one refuses."""
    return httpx2.AsyncClient(headers=headers, timeout=timeout or httpx2.Timeout(30), trust_env=False)


class Recorder:
    """Wraps the server app and keeps the headers of every HTTP request that reaches it."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.requests: list[dict[str, str]] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            self.requests.append({k.decode().lower(): v.decode() for k, v in scope["headers"]})
        await self.app(scope, receive, send)


def _mcp_server() -> MCPServer:
    server = MCPServer("probe-target")

    @server.tool()
    def add(a: int, b: int) -> int:
        return a + b

    @server.tool()
    def echo(text: str) -> str:
        return text

    return server


@asynccontextmanager
async def serving(app: Any) -> AsyncIterator[int]:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="on"))
    task = asyncio.create_task(server.serve())
    try:
        async with asyncio.timeout(START_SECONDS):
            while not server.started:
                if task.done():
                    task.result()
                await asyncio.sleep(0.05)
        yield int(server.servers[0].sockets[0].getsockname()[1])
    finally:
        server.should_exit = True
        await task


def _free_port() -> int:
    with socket.socket() as probe_socket:
        probe_socket.bind(("127.0.0.1", 0))

        return int(probe_socket.getsockname()[1])


async def test_the_tools_of_a_streamable_http_server_are_listed():
    recorder = Recorder(_mcp_server().streamable_http_app())
    async with serving(recorder) as port:
        server = McpTestServer(type="http", url=f"http://127.0.0.1:{port}/mcp")

        answer = await probe(server, 15, factory=plain_client)

    assert isinstance(answer, McpTestSuccess), answer
    assert sorted(answer.tools) == ["add", "echo"]


async def test_the_tools_of_an_sse_server_are_listed():
    recorder = Recorder(_mcp_server().sse_app())
    async with serving(recorder) as port:
        server = McpTestServer(type="sse", url=f"http://127.0.0.1:{port}/sse")

        answer = await probe(server, 15, factory=plain_client)

    assert isinstance(answer, McpTestSuccess), answer
    assert sorted(answer.tools) == ["add", "echo"]


@pytest.mark.parametrize(("transport", "path"), [("http", "/mcp"), ("sse", "/sse")])
async def test_the_headers_of_the_request_reach_the_server(transport, path):
    app = _mcp_server().streamable_http_app() if transport == "http" else _mcp_server().sse_app()
    recorder = Recorder(app)
    async with serving(recorder) as port:
        server = McpTestServer(
            type=transport, url=f"http://127.0.0.1:{port}{path}", headers={"Authorization": "Bearer token-0123456789"}
        )

        answer = await probe(server, 15, factory=plain_client)

    assert isinstance(answer, McpTestSuccess), answer
    assert recorder.requests
    assert {request.get("authorization") for request in recorder.requests} == {"Bearer token-0123456789"}


async def test_nothing_listening_is_a_connection_failure_not_an_error():
    server = McpTestServer(type="http", url=f"http://127.0.0.1:{_free_port()}/mcp")

    answer = await probe(server, 10, factory=plain_client)

    assert isinstance(answer, McpTestFailure), answer
    assert answer.error_kind == "connection"


async def test_a_server_that_never_answers_is_a_timeout():
    release = asyncio.Event()

    async def hold(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await release.wait()
        writer.close()

    silent = await asyncio.start_server(hold, "127.0.0.1", 0)
    port = silent.sockets[0].getsockname()[1]
    try:
        answer = await probe(McpTestServer(type="http", url=f"http://127.0.0.1:{port}/mcp"), 1, factory=plain_client)
    finally:
        release.set()
        silent.close()

    assert isinstance(answer, McpTestFailure), answer
    assert answer.error_kind == "timeout"


async def test_a_timeout_of_the_http_client_is_a_timeout_too():
    """The client's own read timeout may fire before the probe's: that is still no answer in time."""
    release = asyncio.Event()

    async def hold(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await release.wait()
        writer.close()

    def quick_client(**kwargs):
        return plain_client(**{**kwargs, "timeout": httpx2.Timeout(0.3)})

    silent = await asyncio.start_server(hold, "127.0.0.1", 0)
    port = silent.sockets[0].getsockname()[1]
    try:
        answer = await probe(McpTestServer(type="http", url=f"http://127.0.0.1:{port}/mcp"), 5, factory=quick_client)
    finally:
        release.set()
        silent.close()

    assert isinstance(answer, McpTestFailure), answer
    assert answer.error_kind == "timeout"


async def test_a_failure_does_not_repeat_a_header_value_of_the_request():
    answer = await probe(
        McpTestServer(
            type="http",
            url=f"http://127.0.0.1:{_free_port()}/mcp",
            headers={"Authorization": "Bearer token-0123456789", "X-Key": "key-abcdef-0123"},
        ),
        10,
        factory=plain_client,
    )

    assert isinstance(answer, McpTestFailure), answer
    assert "token-0123456789" not in answer.error
    assert "key-abcdef-0123" not in answer.error


@pytest.mark.parametrize(("transport", "path"), [("http", "/mcp"), ("sse", "/sse")])
async def test_the_guarded_client_never_reaches_a_server_on_this_machine(transport, path):
    app = _mcp_server().streamable_http_app() if transport == "http" else _mcp_server().sse_app()
    recorder = Recorder(app)
    async with serving(recorder) as port:
        server = McpTestServer(type=transport, url=f"http://127.0.0.1:{port}{path}")

        answer = await probe(server, 10)

    assert isinstance(answer, McpTestFailure), answer
    assert answer.error_kind == "connection"
    assert recorder.requests == []
