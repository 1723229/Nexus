# MCP runtime slice

## Status

Implemented a small JSON-RPC runtime for configured `stdio`, `http`, and `sse` MCP transports. `MCPService.validate` now performs a real initialize handshake and records protocol version, server info, capabilities, status, and a safe error summary. Tool discovery is cached in `MCPServer.runtime_json` and exposed through the MCP routes and LibreChat-compatible bootstrap endpoints. Tool calls enforce ownership, optional project binding/editor-or-owner access, request timeouts, and an output limit. Runtime errors omit configured URLs, headers, and secret values.

The ACP agent no longer reaches MCP through the host. The session passes the stdio and http server descriptors to the agent, which starts or contacts them itself (see `modules/session/injection.py`). `MCPRuntime` serves only the management routes: validate, tools and tools/call. Its stdio servers start through `LocalRuntime` with the trimmed default environment plus the server's own `env`, and only for a command listed in `MCP_STDIO_COMMANDS`. An empty list allows none.

## Test commands and results

- `uv run --project . pytest -q tests/unit/modules/test_mcp_runtime.py` passed with 4 tests, including one that refuses a stdio command outside the allow-list.
- `uv run --project . pytest -q tests/unit/modules/test_mcp_runtime.py tests/unit/modules/test_mcp_credentials.py tests/unit/modules/test_mcp_binding.py tests/unit/infrastructure/acp/test_acp_mcp_servers.py tests/integration/mcp` passed with 52 tests.
- `uv run --project . ruff check src/modules/mcp tests/unit/modules/test_mcp_runtime.py` passed.

The first stdio test was run before `runtime.py` existed and failed during collection with `ModuleNotFoundError`, then passed after the minimal implementation. The fixtures use a real subprocess and a real local HTTP server.

## Unresolved

- This repository currently has no Alembic revisions. The new `runtime_json` model column is picked up by `Base.metadata.create_all`, but an existing deployed table requires a follow-up migration when the project establishes its baseline migration policy.
- SSE uses the MCP JSON-RPC POST shape and accepts event-stream `data:` responses. A full long-lived SSE session lifecycle is outside this slice.
