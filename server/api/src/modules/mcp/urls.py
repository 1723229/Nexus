"""Which addresses the API will connect to when it tests a remote MCP server.

The API runs next to the database, the cache and the Docker socket, so a test that connects wherever a
caller points it would let any account probe them. Only public addresses are allowed: the URL must be
http or https, hold no credentials, and every address its host resolves to must be globally routable.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Iterable
from urllib.parse import urlsplit

from .exceptions import UnsafeMcpUrlError

SCHEMES = ("http", "https")
DEFAULT_PORTS = {"http": 80, "https": 443}
URL_MAX_LENGTH = 2048


def _is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    return ip.is_global


def parse(url: str) -> tuple[str, int]:
    """The host and port a remote MCP server URL names.

    Raises:
        UnsafeMcpUrlError: The URL is too long, is not http or https, names no host, carries credentials,
            or has a port that is not one.
    """
    if len(url) > URL_MAX_LENGTH:
        raise UnsafeMcpUrlError()

    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise UnsafeMcpUrlError() from error

    if parts.scheme not in SCHEMES or not parts.hostname:
        raise UnsafeMcpUrlError()

    if parts.username or parts.password:
        raise UnsafeMcpUrlError()

    return parts.hostname, port or DEFAULT_PORTS[parts.scheme]


def check_addresses(addresses: Iterable[str]) -> None:
    """Refuse unless there is at least one address and every one is globally routable.

    Raises:
        UnsafeMcpUrlError: An address is loopback, private, link-local, shared, reserved or not an address.
    """
    found = list(addresses)
    if not found or not all(_is_public(address) for address in found):
        raise UnsafeMcpUrlError()


async def public_endpoint(url: str) -> tuple[str, int, list[str]]:
    """The host, the port and the addresses of a URL, once every address is known to be public.

    Raises:
        UnsafeMcpUrlError: The URL is refused by ``parse``, does not resolve, or resolves to a non-public address.
    """
    host, port = parse(url)
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as error:
        raise UnsafeMcpUrlError() from error

    addresses = [str(info[4][0]) for info in infos]
    check_addresses(addresses)

    return host, port, addresses
