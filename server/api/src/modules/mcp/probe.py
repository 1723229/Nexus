"""Connect to a remote MCP server and list its tools, through a client that only reaches public addresses.

A server that cannot be reached is an expected answer, not an error: the result says so with ``ok`` false. The
text of a failure never carries a header value the caller sent.
"""

import asyncio
from collections.abc import Callable

import httpx2
from mcp import Client
from mcp.client._transport import Transport
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

from .guarded_client import guarded_client
from .schemas import McpTestFailure, McpTestResponse, McpTestServer, McpTestSuccess

MAX_TOOL_PAGES = 20
MIN_SECRET_LENGTH = 4

ClientFactory = Callable[..., httpx2.AsyncClient]


def _secrets(headers: dict[str, str]) -> list[str]:
    found: list[str] = []
    for value in headers.values():
        for piece in (value, *value.split()):
            if len(piece) >= MIN_SECRET_LENGTH and piece not in found:
                found.append(piece)

    return found


def _scrub(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        text = text.replace(secret, "***")

    return text


def _leaf(error: BaseException) -> BaseException:
    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]

    return error


async def _tool_names(transport: Transport) -> list[str]:
    names: list[str] = []
    async with Client(transport) as client:
        cursor: str | None = None
        for _ in range(MAX_TOOL_PAGES):
            page = await client.list_tools(cursor=cursor)
            names.extend(tool.name for tool in page.tools)
            cursor = page.next_cursor
            if cursor is None:
                return names

    raise ValueError("The server returned too many tool pages.")


async def _list_tools(server: McpTestServer, timeout: float, factory: ClientFactory) -> list[str]:
    headers = server.headers or None
    if server.type == "sse":
        return await _tool_names(
            sse_client(server.url, headers=headers, timeout=timeout, sse_read_timeout=timeout, httpx_client_factory=factory)
        )

    async with factory(headers=headers, timeout=httpx2.Timeout(timeout)) as http:
        return await _tool_names(streamable_http_client(server.url, http_client=http))


async def probe(server: McpTestServer, timeout: float, *, factory: ClientFactory = guarded_client) -> McpTestResponse:
    """Connect, list the tools and close.

    ``factory`` makes the HTTP client. It is the guarded one, except in a test of the protocol itself, which
    needs a server on this machine.
    """
    secrets = _secrets(server.headers)
    try:
        async with asyncio.timeout(timeout):
            return McpTestSuccess(tools=await _list_tools(server, timeout, factory))
    except Exception as error:
        leaf = _leaf(error)
        text = _scrub(f"{type(leaf).__name__}: {leaf}" if str(leaf) else type(leaf).__name__, secrets)
        # Two clocks run for the same time here, this one and the HTTP client's own read timeout, and either
        # may fire first. Both mean the server did not answer in time.
        if isinstance(leaf, TimeoutError | httpx2.TimeoutException):
            return McpTestFailure(error=f"No answer within {timeout:g} seconds.", error_kind="timeout")
        if isinstance(leaf, MCPError | httpx2.HTTPError | OSError):
            return McpTestFailure(error=text, error_kind="connection")

        return McpTestFailure(error=text, error_kind="unknown")
