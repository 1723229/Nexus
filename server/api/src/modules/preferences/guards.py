"""What a signed-in account may not do through the engine's settings routes.

MCP servers are kept in the API's own tables, and one that reached ``settings.json`` would be started by a
sandbox with whatever command the request named. The engine's own MCP routes are covered in ``routes``;
this covers the other way in, the settings patch.
"""

import json
from typing import Any

from fastapi import Request

from ...infrastructure.http_exceptions import UnprocessableEntityException

SETTINGS_PATH = "/api/settings"


def writes_mcp_config(method: str, path: str, payload: Any) -> bool:
    """Whether a request is a settings patch that carries an ``mcp_config`` in its agent settings diff."""
    if method != "PATCH" or path.rstrip("/") != SETTINGS_PATH:
        return False

    if not isinstance(payload, dict):
        return False

    diff = payload.get("agent_settings_diff")

    return isinstance(diff, dict) and "mcp_config" in diff


async def refuse_mcp_config_writes(request: Request) -> None:
    """Answer 422 to a settings patch that writes MCP servers.

    A body that is not JSON is left to the route, which answers for it.

    Raises:
        UnprocessableEntityException: The patch carries an ``mcp_config``.
    """
    if request.method != "PATCH":
        return

    try:
        payload = json.loads(await request.body())
    except ValueError:
        return

    if writes_mcp_config(request.method, request.url.path, payload):
        raise UnprocessableEntityException(detail="MCP servers are managed through the MCP routes, not the settings.")
