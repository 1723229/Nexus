"""Which remote MCP server addresses the API will connect to for a test."""

import pytest

from src.modules.common.utils.error_handler import map_exception
from src.modules.mcp.exceptions import UnsafeMcpUrlError
from src.modules.mcp.urls import check_addresses, parse, public_endpoint


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://mcp.example.com/mcp", ("mcp.example.com", 443)),
        ("http://mcp.example.com/sse", ("mcp.example.com", 80)),
        ("https://mcp.example.com:8443/x", ("mcp.example.com", 8443)),
        ("HTTPS://Mcp.Example.com", ("mcp.example.com", 443)),
    ],
)
def test_an_http_or_https_url_gives_its_host_and_port(url, expected):
    assert parse(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "ftp://x.example/",
        "file:///etc/passwd",
        "stdio:server",
        "http://",
        "//x.example/",
        "x.example/mcp",
        "https://user:secret@x.example/",
        "https://:secret@x.example/",
        "https://x.example:99999/",
        "https://x.example:abc/",
        "https://" + "a" * 3000 + ".example/",
    ],
)
def test_anything_else_is_refused(url):
    with pytest.raises(UnsafeMcpUrlError):
        parse(url)


@pytest.mark.parametrize("addresses", [["93.184.216.34"], ["2606:2800:220:1:248:1893:25c8:1946"], ["93.184.216.34", "8.8.8.8"]])
def test_public_addresses_pass(addresses):
    check_addresses(addresses)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "::1",
        "10.0.0.1",
        "172.16.0.5",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "fe80::1",
        "fc00::1",
        "not-an-ip",
        "",
    ],
)
def test_a_non_public_address_is_refused(address):
    with pytest.raises(UnsafeMcpUrlError):
        check_addresses([address])


def test_one_private_address_among_public_ones_refuses_the_lot():
    with pytest.raises(UnsafeMcpUrlError):
        check_addresses(["93.184.216.34", "10.0.0.1"])


def test_no_address_at_all_is_refused():
    with pytest.raises(UnsafeMcpUrlError):
        check_addresses([])


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/mcp",
        "http://localhost/mcp",
        "http://[::1]/mcp",
        "http://169.254.169.254/latest/meta-data",
        "http://10.1.2.3/mcp",
        "http://0.0.0.0/mcp",
    ],
)
async def test_a_url_that_resolves_to_a_non_public_address_is_refused(url):
    with pytest.raises(UnsafeMcpUrlError):
        await public_endpoint(url)


async def test_a_public_literal_address_is_accepted_without_a_lookup_by_name():
    assert await public_endpoint("http://93.184.216.34/mcp") == ("93.184.216.34", 80, ["93.184.216.34"])


async def test_a_name_that_does_not_resolve_is_refused():
    with pytest.raises(UnsafeMcpUrlError):
        await public_endpoint("https://no-such-host.invalid/mcp")


def test_the_refusal_is_a_422_that_does_not_repeat_the_address():
    answered = map_exception(UnsafeMcpUrlError("http://10.0.0.1/secret-path"))

    assert answered.status_code == 422
    assert answered.detail == UnsafeMcpUrlError.public_detail
    assert "10.0.0.1" not in answered.detail
