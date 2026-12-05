"""The client the MCP connection test uses, against a real server on this machine."""

import asyncio

import httpx2
import pytest

from src.modules.mcp.guarded_client import guarded_client


class _Server:
    def __init__(self) -> None:
        self.connections = 0
        self.port = 0

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()


@pytest.fixture
async def local_server():
    server = _Server()
    started = await asyncio.start_server(server._handle, "127.0.0.1", 0)
    server.port = started.sockets[0].getsockname()[1]
    try:
        yield server
    finally:
        started.close()
        await started.wait_closed()


async def test_the_server_answers_a_client_that_does_not_check(local_server):
    async with httpx2.AsyncClient(trust_env=False) as plain:
        answered = await plain.get(f"http://127.0.0.1:{local_server.port}/")

    assert answered.status_code == 200
    assert local_server.connections == 1


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
async def test_a_connection_to_this_machine_is_refused_before_it_opens(local_server, host):
    async with guarded_client() as client:
        with pytest.raises(httpx2.ConnectError):
            await client.get(f"http://{host}:{local_server.port}/")

    assert local_server.connections == 0


async def test_a_name_that_does_not_resolve_is_refused():
    async with guarded_client() as client:
        with pytest.raises(httpx2.ConnectError):
            await client.get("https://no-such-host.invalid/")


async def test_the_client_neither_follows_redirects_nor_reads_the_environment():
    async with guarded_client() as client:
        assert client.follow_redirects is False
        assert client.trust_env is False
