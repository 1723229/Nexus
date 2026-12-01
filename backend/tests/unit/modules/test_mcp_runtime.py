import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from src.modules.mcp.runtime import MCPRuntime

STDIO_FIXTURE = r"""
import json
import sys

for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    if method == "initialize":
        result = {
            "protocolVersion": "2024-11-05",
            "serverInfo": {"name": "fixture", "version": "1.0"},
            "capabilities": {"tools": {}},
        }
    elif method == "notifications/initialized":
        continue
    elif method == "tools/list":
        result = {"tools": [{"name": "echo", "description": "Echo text", "inputSchema": {"type": "object"}}]}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": request["params"]["arguments"]["text"]}]}
    else:
        result = {"error": {"code": -32601, "message": "unknown"}}
    if "id" in request:
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
"""


@pytest.mark.asyncio
async def test_stdio_runtime_performs_initialize_lists_and_calls_tool(tmp_path):
    fixture = tmp_path / "mcp_fixture.py"
    fixture.write_text(STDIO_FIXTURE, encoding="utf-8")
    runtime = MCPRuntime(timeout_seconds=3, output_limit=4096, allowed_commands=(sys.executable,))
    server = {
        "transport": "stdio",
        "endpoint": sys.executable,
        "config": {"command": sys.executable, "args": [str(fixture)]},
    }

    status = await runtime.validate(server)
    assert status["status"] == "connected"
    assert status["protocolVersion"] == "2024-11-05"
    assert status["serverInfo"]["name"] == "fixture"

    tools = await runtime.list_tools(server)
    assert tools[0]["name"] == "echo"

    called = await runtime.call_tool(server, "echo", {"text": "hello"})
    assert called["content"][0]["text"] == "hello"


@pytest.mark.asyncio
async def test_stdio_runtime_refuses_a_command_that_is_not_allowed(tmp_path):
    fixture = tmp_path / "mcp_fixture.py"
    fixture.write_text(STDIO_FIXTURE, encoding="utf-8")
    server = {
        "transport": "stdio",
        "endpoint": sys.executable,
        "config": {"command": sys.executable, "args": [str(fixture)]},
    }

    for allowed in ((), ("some-other-command",)):
        status = await MCPRuntime(timeout_seconds=3, allowed_commands=allowed).validate(server)

        assert status["valid"] is False
        assert "not allowed" in status["error"]


@pytest.mark.asyncio
async def test_http_runtime_uses_real_local_json_rpc_server():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers["Content-Length"])
            request = __import__("json").loads(self.rfile.read(length))
            method = request["method"]
            if method == "initialize":
                result = {"protocolVersion": "2024-11-05", "serverInfo": {"name": "http-fixture"}, "capabilities": {}}
            elif method == "tools/list":
                result = {"tools": [{"name": "ping", "inputSchema": {"type": "object"}}]}
            else:
                result = {"content": [{"type": "text", "text": "pong"}]}
            payload = __import__("json").dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        runtime = MCPRuntime(timeout_seconds=3)
        config = {"transport": "http", "endpoint": f"http://127.0.0.1:{server.server_port}/mcp", "config": {}}
        assert (await runtime.validate(config))["status"] == "connected"
        assert (await runtime.list_tools(config))[0]["name"] == "ping"
        assert (await runtime.call_tool(config, "ping", {}))["content"][0]["text"] == "pong"
    finally:
        server.shutdown()
        thread.join(timeout=2)


@pytest.mark.asyncio
async def test_sse_runtime_establishes_message_endpoint_and_reuses_session():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path != "/sse":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(f"event: endpoint\ndata: /message?sessionId={uuid.uuid4()}\n\n".encode())
            self.wfile.flush()

        def do_POST(self):  # noqa: N802
            if not self.path.startswith("/message?"):
                self.send_error(404)
                return
            length = int(self.headers["Content-Length"])
            request = __import__("json").loads(self.rfile.read(length))
            method = request.get("method")
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "sse-fixture", "version": "1.0"},
                    "capabilities": {"tools": {}},
                }
            elif method == "tools/list":
                result = {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]}
            elif method == "tools/call":
                result = {"content": [{"type": "text", "text": request["params"]["arguments"]["text"]}]}
            elif method == "notifications/initialized":
                self.send_response(202)
                self.end_headers()
                return
            else:
                result = {"error": {"code": -32601, "message": "unknown"}}
            payload = __import__("json").dumps({"jsonrpc": "2.0", "id": request.get("id"), "result": result}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        runtime = MCPRuntime(timeout_seconds=3)
        config = {"transport": "sse", "endpoint": f"http://127.0.0.1:{server.server_port}/sse", "config": {}}
        status = await runtime.validate(config)
        assert status["status"] == "connected"
        assert status["serverInfo"]["name"] == "sse-fixture"
        assert (await runtime.list_tools(config))[0]["name"] == "echo"
        assert (await runtime.call_tool(config, "echo", {"text": "hello"}))["content"][0]["text"] == "hello"
    finally:
        server.shutdown()
        thread.join(timeout=2)
