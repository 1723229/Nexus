"""The MCP connection test through the full route layer, on two real workers and a real login."""

import asyncio

import httpx
import psutil  # type: ignore[import-untyped]
import pytest

from src.modules.mcp.exceptions import UnsafeMcpUrlError


class _Listener:
    """A server on this machine that counts the connections made to it and answers none."""

    def __init__(self) -> None:
        self.connections = 0
        self.port = 0

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        writer.close()


@pytest.fixture
async def listener():
    counted = _Listener()
    server = await asyncio.start_server(counted._handle, "127.0.0.1", 0)
    counted.port = server.sockets[0].getsockname()[1]
    try:
        yield counted
    finally:
        server.close()
        await server.wait_closed()


def _descendants(pid: int) -> set[tuple[int, tuple[str, ...]]]:
    return {(child.pid, tuple(child.cmdline())) for child in psutil.Process(pid).children(recursive=True)}


async def test_somebody_signed_out_cannot_use_it(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        refused = await anonymous.post("/api/mcp/test", json={"server": {"type": "http", "url": "https://x.example/mcp"}})

    assert refused.status_code == 401


@pytest.mark.parametrize(
    "server",
    [
        {"command": "touch"},
        {"type": "stdio", "command": "touch"},
        {"transport": "stdio", "command": "touch"},
    ],
)
async def test_a_command_is_refused_and_nothing_is_started_in_the_api(live, tmp_path, server):
    owner = await live.signed_in("owner")
    marker = tmp_path / "ran"
    before = _descendants(live.pid)

    answered = await owner.post("/api/mcp/test", json={"server": {**server, "args": [str(marker)]}})

    assert answered.status_code == 422, answered.text[:300]
    await asyncio.sleep(2)
    assert not marker.exists()
    assert _descendants(live.pid) == before


@pytest.mark.parametrize("transport", ["http", "sse"])
async def test_this_machine_is_never_connected_to(live, listener, transport):
    owner = await live.signed_in("owner")
    urls = [
        f"http://127.0.0.1:{listener.port}/mcp",
        f"http://localhost:{listener.port}/mcp",
        f"http://[::1]:{listener.port}/mcp",
    ]

    for url in urls:
        answered = await owner.post("/api/mcp/test", json={"server": {"type": transport, "url": url}})

        assert answered.status_code == 422, (url, answered.text[:300])
        assert answered.json()["detail"] == UnsafeMcpUrlError.public_detail

    assert listener.connections == 0


@pytest.mark.parametrize(
    "url",
    ["http://169.254.169.254/latest/meta-data", "http://10.0.0.1/mcp", "http://192.168.1.1/mcp", "http://0.0.0.0/mcp"],
)
async def test_private_and_metadata_addresses_are_refused_without_echoing_them(live, url):
    owner = await live.signed_in("owner")

    answered = await owner.post("/api/mcp/test", json={"server": {"type": "http", "url": url}})

    assert answered.status_code == 422, answered.text[:300]
    assert answered.json()["detail"] == UnsafeMcpUrlError.public_detail
    assert url.split("//")[1].split("/")[0] not in answered.text


async def test_a_url_with_credentials_or_another_scheme_is_refused(live):
    owner = await live.signed_in("owner")

    for url in ("https://user:secret@mcp.example.com/mcp", "file:///etc/passwd", "ftp://mcp.example.com/"):
        answered = await owner.post("/api/mcp/test", json={"server": {"type": "http", "url": url}})

        assert answered.status_code == 422, (url, answered.text[:300])
        assert "secret" not in answered.text
