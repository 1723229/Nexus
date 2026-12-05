"""What a signed-in account may not do through the engine's settings routes.

MCP servers are kept in the API's own tables, and one that reached ``settings.json`` would be started by a
sandbox with whatever command the request named. The engine's own MCP routes are covered in ``routes``;
this covers the other way in, the settings patch.
"""

import json
from typing import Any

from fastapi import Request, Response

from ...infrastructure.dependencies import AsyncSessionDep
from ...infrastructure.http_exceptions import UnprocessableEntityException
from ..gateway.throttle import costly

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


def validates_a_profile(method: str, path: str) -> bool:
    """Whether a request makes the API send a test completion to the endpoint a profile names."""
    return method == "POST" and path.rstrip("/").startswith("/api/profiles/") and path.rstrip("/").endswith("/validate")


async def throttle_profile_validation(request: Request, response: Response, db: AsyncSessionDep) -> None:
    """Count a profile validation against the account's shared budget; every other request passes.

    The engine's validate route calls whatever address the profile carries, from this process, so it is
    limited like the other requests that reach outside the API.

    Raises:
        RateLimitException: The account has spent its budget for this window.
    """
    if validates_a_profile(request.method, request.url.path):
        await costly(request, response, db)
