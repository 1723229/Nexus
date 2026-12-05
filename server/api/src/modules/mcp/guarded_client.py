"""An HTTP client that connects only to public addresses, checked where the connection is made.

Checking a URL before connecting leaves a gap: the name can resolve to another address by the time the
connection opens. Here the check is the connection itself. Every connection the client opens, including a
redirect on the same origin and the message requests of an SSE session, resolves the host, refuses unless
every address is globally routable, and connects to one of those addresses. TLS still verifies the
certificate against the host name in the URL.
"""

import asyncio
import socket
from collections.abc import Iterable
from typing import Any

import httpcore2
import httpx2

from .exceptions import UnsafeMcpUrlError
from .urls import check_addresses

DEFAULT_TIMEOUT_SECONDS = 30.0


class PublicOnlyBackend(httpcore2.AsyncNetworkBackend):
    """Opens TCP connections only to addresses that ``check_addresses`` accepts."""

    def __init__(self) -> None:
        self._inner = httpcore2.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (socket.gaierror, UnicodeError) as error:
            raise httpcore2.ConnectError("The host did not resolve.") from error

        addresses = [str(info[4][0]) for info in infos]
        try:
            check_addresses(addresses)
        except UnsafeMcpUrlError as error:
            raise httpcore2.ConnectError("The host resolves to an address that is not public.") from error

        failure: httpcore2.ConnectError | None = None
        for address in addresses:
            try:
                return await self._inner.connect_tcp(address, port, timeout, local_address, socket_options)
            except httpcore2.ConnectError as error:
                failure = error

        raise failure or httpcore2.ConnectError("No address could be connected.")

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        raise httpcore2.ConnectError("Unix sockets are not allowed.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def guarded_client(
    headers: dict[str, str] | None = None,
    timeout: httpx2.Timeout | None = None,
    auth: httpx2.Auth | None = None,
) -> httpx2.AsyncClient:
    """A client whose every connection goes through ``PublicOnlyBackend``; the signature of the mcp factory.

    The environment is not read, so a proxy set there cannot carry a request around the check. The connection
    pool is httpx2's own with its network backend replaced, which reaches into a private attribute of httpx2
    2.17.0: the test of this module fails if an upgrade moves it.
    """
    transport = httpx2.AsyncHTTPTransport(trust_env=False)
    pool = transport._pool
    if not isinstance(pool, httpcore2.AsyncConnectionPool):
        raise RuntimeError("The httpx2 transport no longer uses a plain connection pool.")
    pool._network_backend = PublicOnlyBackend()

    return httpx2.AsyncClient(
        transport=transport,
        trust_env=False,
        follow_redirects=False,
        headers=headers,
        timeout=timeout or httpx2.Timeout(DEFAULT_TIMEOUT_SECONDS),
        auth=auth,
    )
