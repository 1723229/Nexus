"""The engine's settings, profile and provider-connection routes, served to the signed-in account only.

Not mounted, on purpose: the MCP routes of settings (the API keeps MCP servers in its own tables, and a
server started from a request would run in this process) and the ACP model discovery (it starts the adapter
in this process). The first are answered 404 here, ahead of the engine's own.
"""

from fastapi import APIRouter, Depends
from nexus.agent_server.agent_profiles_router import agent_profiles_router
from nexus.agent_server.meta_profiles_router import meta_profiles_router
from nexus.agent_server.profiles_router import profiles_router
from nexus.agent_server.provider_connections_router import provider_connections_router
from nexus.agent_server.settings_router import settings_router
from starlette.responses import Response

from ...infrastructure.auth.dependencies import get_current_principal
from ...infrastructure.auth.deps import CurrentPrincipalDep
from .guards import refuse_mcp_config_writes, throttle_profile_validation

router = APIRouter(
    prefix="/api",
    tags=["Preferences"],
    dependencies=[
        Depends(get_current_principal),
        Depends(refuse_mcp_config_writes),
        Depends(throttle_profile_validation),
    ],
)


@router.get("/settings/experimental")
async def platform_features() -> list[dict]:
    return [
        {
            "key": "conversation_mentions",
            "label": "Conversation mentions",
            "description": "Link to a conversation you can access from the composer.",
            "enabled": True,
        }
    ]


@router.api_route("/settings/mcp/{settings_key}", methods=["POST", "PATCH", "DELETE"], include_in_schema=False)
async def mcp_servers_are_not_kept_here(settings_key: str, principal: CurrentPrincipalDep) -> Response:
    return Response(status_code=404, content=b'{"detail":"Not Found"}', media_type="application/json")


for engine_router in (
    settings_router,
    profiles_router,
    agent_profiles_router,
    meta_profiles_router,
    provider_connections_router,
):
    router.include_router(engine_router)
