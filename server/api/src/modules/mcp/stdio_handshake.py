"""Executed inside the sandbox image. stdout carries only the validated tools/list result."""

import json
import os
import subprocess
import sys


def main() -> None:
    env = json.loads(os.environ.pop("NEXUS_PROBE_ENV"))
    with subprocess.Popen(
        sys.argv[1:], env={**os.environ, **env}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as server:
        stdin, stdout = server.stdin, server.stdout
        assert stdin is not None and stdout is not None

        def send(**fields: object) -> None:
            stdin.write(json.dumps({"jsonrpc": "2.0", **fields}).encode() + b"\n")
            stdin.flush()

        def receive(expected: int) -> dict:
            while True:
                line = stdout.readline(262145)
                if not line or len(line) > 262144:
                    raise ValueError("Invalid MCP response")
                message = json.loads(line)
                if message.get("id") == expected:
                    result = message["result"]
                    if not isinstance(result, dict):
                        raise ValueError("Invalid result")
                    return result

        try:
            send(
                method="initialize",
                id=1,
                params={"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "Nexus", "version": "1"}},
            )
            result = receive(1)
            if not result.get("protocolVersion"):
                raise ValueError("Missing protocol negotiation")
            send(method="notifications/initialized")
            params: dict[str, str] = {}
            names: list[str] = []
            for request_id in range(2, 22):
                send(method="tools/list", id=request_id, params=params)
                page = receive(request_id)
                names.extend(tool["name"] for tool in page["tools"])
                if len(names) > 1000 or any(not isinstance(n, str) or len(n) > 128 for n in names):
                    raise ValueError("Too many tools or invalid names")
                if not page.get("nextCursor"):
                    print(json.dumps(names), flush=True)
                    return
                params = {"cursor": page["nextCursor"]}
            raise ValueError("Too many MCP pages")
        finally:
            server.kill()


if __name__ == "__main__":
    main()
