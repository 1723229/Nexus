"""Relay an authorized legacy SSE MCP server to a stdio-only MCP client."""

import json
import os

import anyio
from mcp.client.sse import sse_client
from mcp.server.stdio import stdio_server


async def main() -> None:
    url = os.environ.pop("NEXUS_MCP_SSE_URL")
    headers = json.loads(os.environ.pop("NEXUS_MCP_SSE_HEADERS"))
    async with stdio_server() as (stdin, stdout), sse_client(url, headers=headers) as (incoming, outgoing):
        async with anyio.create_task_group() as group:
            async def relay(source, destination):
                async for message in source:
                    if isinstance(message, Exception):
                        raise message
                    await destination.send(message)
                group.cancel_scope.cancel()

            group.start_soon(relay, stdin, outgoing)
            group.start_soon(relay, incoming, stdout)


if __name__ == "__main__":
    anyio.run(main)
