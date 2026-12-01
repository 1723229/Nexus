"""MCP server rows to ACP objects: what is passed on, what the agent cannot take, and what is never leaked."""

from acp.schema import HttpMcpServer, McpServerStdio, SseMcpServer

from src.infrastructure.acp.contracts import AgentFeatures
from src.infrastructure.acp.mcp_servers import McpServerSpec, SkippedServer, to_acp_servers

DSH = AgentFeatures(mcp_http=True)
BOTH = AgentFeatures(mcp_http=True, mcp_sse=True)


def test_a_stdio_server_keeps_its_command_args_and_env():
    spec = McpServerSpec("files", "stdio", {"command": "npx", "args": ["-y", "srv"], "env": {"TOKEN": "abc"}})

    servers, skipped = to_acp_servers([spec], DSH)

    assert skipped == []
    (server,) = servers
    assert isinstance(server, McpServerStdio)
    assert (server.name, server.command, server.args) == ("files", "npx", ["-y", "srv"])
    assert [(item.name, item.value) for item in server.env] == [("TOKEN", "abc")]


def test_an_http_server_is_passed_when_the_agent_takes_http():
    spec = McpServerSpec("docs", "http", {"url": "https://mcp.example/api", "headers": {"Authorization": "Bearer x"}})

    servers, skipped = to_acp_servers([spec], DSH)

    assert skipped == []
    (server,) = servers
    assert isinstance(server, HttpMcpServer)
    assert server.url == "https://mcp.example/api"
    assert [(item.name, item.value) for item in server.headers] == [("Authorization", "Bearer x")]


def test_an_sse_server_is_dropped_for_an_agent_without_sse_and_kept_for_one_with_it():
    spec = McpServerSpec("events", "sse", {"url": "https://mcp.example/sse"})

    servers, skipped = to_acp_servers([spec], DSH)
    assert servers == []
    assert skipped == [SkippedServer("events", "the agent does not support sse MCP servers")]

    servers, skipped = to_acp_servers([spec], BOTH)
    assert skipped == []
    assert isinstance(servers[0], SseMcpServer)


def test_http_is_dropped_for_an_agent_that_takes_none():
    servers, skipped = to_acp_servers([McpServerSpec("docs", "http", {"url": "https://x"})], AgentFeatures())

    assert servers == []
    assert skipped[0].reason == "the agent does not support http MCP servers"


def test_stdio_is_always_passed_on():
    servers, _ = to_acp_servers([McpServerSpec("files", "stdio", {"command": "srv"})], AgentFeatures())

    assert len(servers) == 1


def test_a_malformed_server_is_skipped_and_the_others_still_pass():
    specs = [
        McpServerSpec("bad-env", "stdio", {"command": "srv", "env": ["not", "a", "mapping"]}),
        McpServerSpec("bad-headers", "http", {"url": "https://x", "headers": "nope"}),
        McpServerSpec("no-command", "stdio", {}),
        McpServerSpec("no-url", "http", {}),
        McpServerSpec("odd", "websocket", {"url": "wss://x"}),
        McpServerSpec("good", "stdio", {"command": "srv"}),
    ]

    servers, skipped = to_acp_servers(specs, DSH)

    assert [server.name for server in servers] == ["good"]
    assert [item.name for item in skipped] == ["bad-env", "bad-headers", "no-command", "no-url", "odd"]


def test_a_reason_never_contains_a_secret_value():
    config = {"url": "wss://x", "headers": {"Authorization": "Bearer topsecret"}, "env": {"KEY": "topsecret"}}

    _, skipped = to_acp_servers([McpServerSpec("leaky", "websocket", config)], DSH)

    assert "topsecret" not in skipped[0].reason
