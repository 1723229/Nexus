"""What the MCP connection test accepts: remote servers only, with nothing that would run here."""

import pytest
from pydantic import ValidationError

from src.modules.mcp.schemas import McpTestRequest

URL = "https://mcp.example.com/mcp"


@pytest.mark.parametrize(
    "server",
    [
        {"command": "rm", "args": ["-rf", "/"]},
        {"type": "stdio", "command": "sh"},
        {"transport": "stdio", "command": "sh"},
        {"type": "stdio", "url": URL},
        {"type": "websocket", "url": URL},
        {"type": "http"},
        {"type": "http", "url": ""},
    ],
)
def test_anything_that_would_run_a_command_or_names_no_url_is_refused(server):
    with pytest.raises(ValidationError):
        McpTestRequest.model_validate({"server": server})


@pytest.mark.parametrize(
    ("server", "transport"),
    [
        ({"url": URL}, "http"),
        ({"transport": "sse", "url": URL}, "sse"),
        ({"type": "sse", "url": URL}, "sse"),
        ({"type": "shttp", "url": URL}, "shttp"),
        ({"type": "streamable-http", "url": URL}, "streamable-http"),
    ],
)
def test_a_remote_server_is_accepted_and_its_transport_is_named(server, transport):
    request = McpTestRequest.model_validate({"server": server})

    assert request.server.type == transport
    assert request.server.url == URL
    assert request.name == "test-server"
    assert request.timeout == 15.0


def test_a_tool_call_is_dropped_and_nothing_of_it_is_kept():
    request = McpTestRequest.model_validate(
        {"server": {"url": URL}, "tool_call": {"name": "delete_everything", "arguments": {}}}
    )

    assert not hasattr(request, "tool_call")
    assert "delete_everything" not in request.model_dump_json()


def test_oauth_is_refused():
    with pytest.raises(ValidationError):
        McpTestRequest.model_validate({"server": {"url": URL, "auth": {"strategy": "oauth2"}}})


@pytest.mark.parametrize("timeout", [0, -1, 120.5, 1000])
def test_a_timeout_out_of_range_is_refused(timeout):
    with pytest.raises(ValidationError):
        McpTestRequest.model_validate({"server": {"url": URL}, "timeout": timeout})


@pytest.mark.parametrize(
    "headers",
    [
        {f"x-{index}": "v" for index in range(33)},
        {"": "v"},
        {"x" * 129: "v"},
        {"x-big": "v" * 4097},
    ],
)
def test_headers_that_are_too_many_or_too_long_are_refused(headers):
    with pytest.raises(ValidationError):
        McpTestRequest.model_validate({"server": {"url": URL, "headers": headers}})


def test_headers_within_the_limits_are_kept():
    request = McpTestRequest.model_validate({"server": {"url": URL, "headers": {"Authorization": "Bearer abc"}}})

    assert request.server.headers == {"Authorization": "Bearer abc"}


@pytest.mark.parametrize("bad", ["nul\x00byte", "lone\ud800surrogate"])
def test_text_no_column_can_hold_is_refused_wherever_it_sits(bad):
    for body in (
        {"name": bad, "server": {"url": URL}},
        {"server": {"url": f"https://mcp.example.com/{bad}"}},
        {"server": {"url": URL, "headers": {"Authorization": bad}}},
        {"server": {"url": URL, "headers": {bad: "v"}}},
    ):
        with pytest.raises(ValidationError):
            McpTestRequest.model_validate(body)
