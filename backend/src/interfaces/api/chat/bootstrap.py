from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import select
from starlette.convertors import Convertor, register_url_convertor

from ....infrastructure.acp.contracts import option_labels
from ....infrastructure.acp.providers import default_registry
from ....infrastructure.auth.deps import CurrentPrincipalDep
from ....infrastructure.config.settings import settings
from ....infrastructure.database.session import local_session
from ....infrastructure.dependencies import AsyncSessionDep
from ....modules.common.exceptions import ResourceNotFoundError, ValidationError
from ....modules.common.pagination import MAX_INTEGER_ID
from ....modules.conversation.models import Conversation
from ....modules.conversation.service import ConversationService
from ....modules.mcp.models import MCPServer
from ....modules.mcp.service import MCPService
from ....modules.session.discovery import TTL_SECONDS, default_discovery
from ....modules.session.models import SessionTurn
from ....modules.session.turns import UNFINISHED
from ....modules.user.crud import crud_users

DISCOVERY_TTL_MS = int(TTL_SECONDS * 1000)


class _RoleNameConvertor(Convertor[str]):
    """Match named compatibility roles while leaving numeric RBAC ids to the domain route."""

    regex = r"(?:[A-Za-z][A-Za-z0-9_-]*|\{role_name:role_name\})"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("role_name", _RoleNameConvertor())

router = APIRouter()


@router.get("/categories")
async def categories(principal: CurrentPrincipalDep) -> list[dict[str, str]]:
    """Return the prompt category catalog expected by the native client."""
    return []


@router.get("/memories")
async def memories(principal: CurrentPrincipalDep) -> dict[str, Any]:
    """Return an empty persisted memory catalog when memory storage is unused."""
    return {"memories": [], "totalTokens": 0, "tokenLimit": None, "usagePercentage": None}


# LibreChat's client keeps feature visibility in its startup contract and in the
# named role response.  The platform stores authorization as domain permission
# names, so this small adapter presents the client-facing shape without adding a
# second permission model to the server.
_CLIENT_PERMISSION_DEFAULTS: dict[str, dict[str, bool]] = {
    "PROMPTS": {"USE": False, "CREATE": False, "SHARE": False, "SHARE_PUBLIC": False},
    "BOOKMARKS": {"USE": False},
    "MEMORIES": {"USE": False, "CREATE": False, "UPDATE": False, "READ": False, "OPT_OUT": False},
    "AGENTS": {"USE": True, "CREATE": True, "SHARE": True, "SHARE_PUBLIC": True},
    "MULTI_CONVO": {"USE": True},
    "TEMPORARY_CHAT": {"USE": True},
    "RUN_CODE": {"USE": True},
    "WEB_SEARCH": {"USE": True},
    "PEOPLE_PICKER": {"VIEW_USERS": True, "VIEW_GROUPS": True, "VIEW_ROLES": True},
    "MARKETPLACE": {"USE": True},
    "FILE_SEARCH": {"USE": True},
    "FILE_CITATIONS": {"USE": True},
    "MCP_SERVERS": {"USE": True, "CREATE": True, "SHARE": True, "SHARE_PUBLIC": True},
    "REMOTE_AGENTS": {"USE": True, "CREATE": True, "SHARE": True, "SHARE_PUBLIC": True},
    "SKILLS": {"USE": True, "CREATE": True, "SHARE": True, "SHARE_PUBLIC": True},
    "SHARED_LINKS": {"CREATE": True, "SHARE": True, "SHARE_PUBLIC": True},
    "SCHEDULES": {"USE": True, "CREATE": True},
}


_CLIENT_AGENT_CAPABILITIES = [
    "deferred_tools",
    "execute_code",
    "file_search",
    "web_search",
    "artifacts",
    "subagents",
    "actions",
    "context",
    "skills",
    "ask_user_question",
    "tools",
    "ocr",
]


_REASONING_PARAM_DEFINITION = {
    "key": "reasoning_effort",
    "label": "com_endpoint_reasoning_effort",
    "labelCode": True,
    "description": "com_endpoint_openai_reasoning_effort",
    "descriptionCode": True,
    "type": "enum",
    "default": "",
    "component": "slider",
    "options": ["", "off", "minimal", "low", "medium", "high", "xhigh", "max"],
    "enumMappings": {
        "": "com_ui_auto",
        "off": "com_ui_off",
        "minimal": "com_ui_minimal",
        "low": "com_ui_low",
        "medium": "com_ui_medium",
        "high": "com_ui_high",
        "xhigh": "com_ui_xhigh",
        "max": "com_ui_max",
    },
    "optionType": "model",
    "columnSpan": 4,
}


def _endpoint_config(spec: Any, endpoint_type: str) -> dict[str, Any]:
    """Project one ACP adapter into the native endpoint catalog."""
    return {
        "name": spec.key,
        "order": 0,
        "type": endpoint_type,
        "capabilities": [],
        "customParams": {
            "defaultParamsEndpoint": endpoint_type,
            "reasoningFormat": "reasoning_effort",
            "paramDefinitions": [_REASONING_PARAM_DEFINITION],
        },
    }


def _client_role_permissions(role_name: str) -> dict[str, dict[str, bool]]:
    """Return the native role shape used by the unmodified LibreChat client."""
    role = role_name.upper()
    if role == "ADMIN":
        return {key: value.copy() for key, value in _CLIENT_PERMISSION_DEFAULTS.items()}

    # The first platform release gives regular signed-in users the core catalog
    # and scheduling capabilities.  Memory, prompts, bookmarks and tag-based
    # personalization stay disabled until their storage contracts are shipped.
    regular: dict[str, dict[str, bool]] = {}
    for key in _CLIENT_PERMISSION_DEFAULTS:
        regular[key] = {"USE": True} if key in {"AGENTS", "SKILLS", "MCP_SERVERS", "SCHEDULES"} else {}
    regular["AGENTS"]["CREATE"] = True
    regular["SKILLS"]["CREATE"] = True
    regular["SCHEDULES"]["CREATE"] = True
    return regular


@router.get("/config")
async def config() -> dict[str, Any]:
    """Return the startup contract consumed by the unmodified LibreChat client.

    The client deliberately does not infer whether an authentication method is
    available.  Omitting the pre-login flags makes the native login component
    render only its shell, so the compatibility boundary must expose the same
    explicit booleans as LibreChat's original startup route.
    """
    return {
        "appTitle": settings.APP_NAME or "Nexus",
        "serverDomain": settings.DOMAIN_SERVER or settings.FRONTEND_URL,
        "emailLoginEnabled": settings.ALLOW_EMAIL_LOGIN,
        "registrationEnabled": settings.ALLOW_REGISTRATION,
        "socialLoginEnabled": settings.ALLOW_SOCIAL_LOGIN,
        "socialLogins": [],
        "emailEnabled": False,
        "passwordResetEnabled": settings.ALLOW_PASSWORD_RESET,
        "passkeyLoginEnabled": False,
        "openidLoginEnabled": False,
        "openidAutoRedirect": False,
        "samlLoginEnabled": False,
        "twoFactorAuthenticationRequired": False,
        "minPasswordLength": settings.MIN_PASSWORD_LENGTH,
        "interface": {
            "modelSelect": True,
            "multiModel": False,
            "temporaryChat": True,
            "schedules": True,
            "parameters": True,
            "messageAuthor": "whenDifferent",
            "conversationIcons": False,
            "prompts": False,
            "bookmarks": False,
            "memories": False,
        },
        # Keep the native Agent surface available while making the ordinary
        # chat provider the first endpoint for a new conversation.  LibreChat
        # chooses the lowest configured order as its default, so putting the
        # Agent catalog first opens an empty "My Agents" composer instead of
        # the normal model composer.
        "endpoints": {
            spec.key: {
                "name": spec.key,
                "order": index,
            }
            for index, spec in enumerate(_ordered_provider_specs())
        }
        | {
            "agents": {
                "name": "agents",
                "order": 100,
                "type": "openAI",
                "capabilities": _CLIENT_AGENT_CAPABILITIES,
                "disableBuilder": False,
            }
        },
        # Custom model specs require LibreChat's full `preset` shape. The
        # platform exposes its configured providers through `/api/models`, so
        # keep this list empty until a real spec is configured.
        "modelSpecs": {"list": []},
        "fileUpload": True,
        "fileUploadSseEnabled": False,
        "permissions": _client_role_permissions("ADMIN"),
        "agents": {"capabilities": _CLIENT_AGENT_CAPABILITIES},
        "mcp": {"enabled": True},
        "version": "1.0",
    }


@router.get("/banner")
async def banner() -> None:
    return None


@router.get("/roles/{role_name:role_name}")
async def role(role_name: str, principal: CurrentPrincipalDep) -> dict[str, Any]:
    """Expose the native role lookup shape used during client bootstrap."""
    # The domain role router also owns this URL with an integer path parameter.
    # Compatibility routes are mounted first, so reject numeric segments here
    # instead of allowing them to bypass the shared integer-id bounds.
    if role_name == "{role_name:role_name}":
        raise ValidationError("role name is invalid")
    try:
        numeric_role = int(role_name)
    except ValueError:
        pass
    else:
        if 1 <= numeric_role <= MAX_INTEGER_ID:
            raise ResourceNotFoundError("Role not found")
        raise ValidationError("role id is outside the supported integer range")
    return {"name": role_name.upper(), "permissions": _client_role_permissions(role_name)}


@router.get("/agents/chat/active")
async def active_jobs(principal: CurrentPrincipalDep) -> dict[str, list[str]]:
    async with local_session() as db:
        result = await db.execute(
            select(SessionTurn.conversation_id)
            .join(Conversation, Conversation.id == SessionTurn.conversation_id)
            .where(Conversation.created_by == principal.user_id, SessionTurn.status.in_(UNFINISHED))
            .distinct()
            .order_by(SessionTurn.conversation_id)
        )
        return {"activeJobIds": [str(conversation_id) for conversation_id in result.scalars().all()]}


@router.get("/user/settings/favorites")
async def favorites(principal: CurrentPrincipalDep) -> list[Any]:
    return []


@router.get("/user/settings/pinned-order")
async def pinned_order(principal: CurrentPrincipalDep) -> list[str]:
    return []


@router.get("/user/settings/favorites/tools")
async def tool_favorites(principal: CurrentPrincipalDep) -> list[Any]:
    return []


@router.get("/user/settings/skills/active")
async def skill_states(principal: CurrentPrincipalDep) -> dict[str, bool]:
    return {}


@router.get("/tags")
async def conversation_tags(principal: CurrentPrincipalDep) -> list[dict[str, Any]]:
    """Return the caller's bookmark catalog in the native client shape.

    Conversation bookmarks are not enabled in the current relational schema.  An
    empty catalog is therefore the truthful response and keeps the native client
    from treating a missing optional capability as a transport failure.
    """
    return []


@router.get("/prompts/groups")
async def prompt_groups(
    principal: CurrentPrincipalDep,
    limit: int = Query(default=10, ge=1, le=100),
    cursor: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return the native empty prompt-group page until prompt storage is configured."""
    return {
        "promptGroups": [],
        "pageNumber": "1",
        "pageSize": limit,
        "pages": 0,
        "has_more": False,
        "after": None,
    }


@router.get("/mcp/tools")
async def mcp_tools(principal: CurrentPrincipalDep, db: AsyncSessionDep) -> dict[str, Any]:
    """Expose configured MCP servers with their current tool catalogs."""
    result = await db.execute(select(MCPServer).where(MCPServer.created_by == principal.user_id).order_by(MCPServer.id))
    service = MCPService()
    servers: dict[str, Any] = {}
    for server in result.scalars().all():
        if not server.enabled:
            continue
        try:
            tools = await service.list_tools(server.id, principal.user_id, db)
            authenticated = True
        except Exception:
            tools = []
            authenticated = False
        servers[server.name] = {
            "name": server.name,
            "icon": "",
            "authenticated": authenticated,
            "authConfig": [],
            "tools": tools,
        }
    return {"servers": servers}


@router.get("/mcp/connection/status")
async def mcp_connection_status(principal: CurrentPrincipalDep, db: AsyncSessionDep) -> dict[str, Any]:
    """Report the latest persisted MCP runtime state."""
    result = await db.execute(select(MCPServer).where(MCPServer.created_by == principal.user_id).order_by(MCPServer.id))
    connection_status: dict[str, Any] = {}
    for server in result.scalars().all():
        if not server.enabled:
            continue
        try:
            runtime = json.loads(server.runtime_json)
        except (TypeError, json.JSONDecodeError):
            runtime = {}
        if not isinstance(runtime, dict):
            runtime = {}
        state = str(runtime.get("status", "unobserved"))
        connection_status[server.name] = {
            "requiresOAuth": False,
            "configurationState": "configured" if server.endpoint else "needs_configuration",
            "connectionState": "connected" if state == "connected" else ("error" if state == "error" else "disconnected"),
            "connectionStateSource": "transport" if state in {"connected", "error"} else "unobserved",
            "authorizationState": "not_required",
            "protocolVersion": runtime.get("protocolVersion"),
            "serverInfo": runtime.get("serverInfo", {}),
            "capabilities": runtime.get("capabilities", {}),
            "error": runtime.get("error"),
        }
    return {"success": True, "connectionStatus": connection_status, "oauthTimeout": 300000}


@router.post("/mcp/{server_name}/reinitialize")
async def reinitialize_mcp_server(
    server_name: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
) -> dict[str, Any]:
    server = await db.scalar(select(MCPServer).where(MCPServer.created_by == principal.user_id, MCPServer.name == server_name))
    if server is None:
        raise ResourceNotFoundError("MCP server not found")
    try:
        result = await MCPService().validate(server.id, principal.user_id, db)
    except Exception as error:
        return {
            "success": False,
            "message": str(error),
            "serverName": server_name,
            "failureReason": "unreachable",
        }
    success = result.get("status") in {"connected", "ready"}
    return {
        "success": success,
        "message": "MCP server connected" if success else str(result.get("error") or "MCP initialization failed"),
        "serverName": server_name,
        "failureReason": None if success else "initialization_failed",
        "configurationUpdatedAt": int(server.updated_at.timestamp() * 1000) if server.updated_at else None,
    }


@router.get("/permissions/mcpServer/effective/all")
async def effective_mcp_permissions(principal: CurrentPrincipalDep, db: AsyncSessionDep) -> dict[str, int]:
    """Return effective MCP permissions for the caller's own configured servers."""
    result = await db.execute(
        select(MCPServer.id).where(
            MCPServer.created_by == principal.user_id,
            MCPServer.enabled.is_(True),
        )
    )
    # The caller owns these configured servers, so the native MCP panel needs
    # the full CRUD/share bitmask to render edit, delete, and share actions.
    return {str(server_id): 15 for server_id in result.scalars().all()}


@router.get("/files/config")
async def file_config(principal: CurrentPrincipalDep) -> dict[str, Any]:
    endpoint_defaults = {
        "disabled": False,
        "fileLimit": 10,
        "fileSizeLimit": settings.MAX_UPLOAD_SIZE_BYTES,
        "totalSizeLimit": settings.MAX_UPLOAD_SIZE_BYTES * 10,
        "legacyFileUploadUX": False,
    }
    return {
        "serverFileSizeLimit": settings.MAX_UPLOAD_SIZE_BYTES,
        "fileContextSizeLimit": settings.MAX_UPLOAD_SIZE_BYTES,
        "fileContextCharLimit": 200_000,
        "clientImageResize": {"enabled": False, "maxWidth": 1900, "maxHeight": 1900, "quality": 0.92},
        "endpoints": {
            provider: {**endpoint_defaults} for provider in [spec.key for spec in _ordered_provider_specs()] + ["agents"]
        },
        "defaultLLMDeliveryPath": {"fallback": "provider"},
    }


@router.get("/agents/tools/web_search/auth")
async def web_search_auth(principal: CurrentPrincipalDep) -> dict[str, bool]:
    return {"authenticated": False}


@router.get("/agents/tools/calls")
async def tool_calls(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    conversation_id: str = Query(..., alias="conversationId"),
) -> list[Any]:
    """Return persisted tool-call results for a conversation.

    ACP events do not create a separate tool-call table in the first phase. The
    endpoint still returns the native client shape and enforces conversation
    ownership, so the client can safely poll it while no tool-call results exist.
    """
    try:
        value = int(conversation_id)
    except ValueError as error:
        raise ValidationError("conversationId must be an integer") from error
    if value < 1:
        raise ValidationError("conversationId must be a positive integer")
    await ConversationService().get_for_user(value, principal.user_id, db)
    return []


@router.get("/endpoints/token-config")
async def token_config(principal: CurrentPrincipalDep, endpoint: str | None = Query(default=None)) -> dict[str, Any]:
    """Return an empty token-price map until provider usage accounting is configured."""
    return {endpoint: {}} if endpoint else {}


@router.get("/endpoints/reasoning-capabilities")
async def reasoning_capabilities(
    principal: CurrentPrincipalDep,
    endpoint: str = Query(..., min_length=1, max_length=80),
) -> dict[str, Any]:
    """Expose the reasoning efforts the provider's agent offers, for every model it offers.

    The agent is asked (see ``DiscoveryCache``); the answer is cached for ``expiresInMs``.  The agent's own default, which
    it spells as an empty value, is not listed: choosing nothing is how the client asks for it.  A provider that is not
    enabled or cannot be reached has no capabilities, and the client then draws no Thinking control for it.
    """
    found = await default_discovery().capabilities(endpoint)
    if found is None or not found.options.models:
        return {"capabilities": {}, "expiresInMs": DISCOVERY_TTL_MS}
    efforts = [item.value for item in found.options.efforts if item.value]
    if not efforts:
        return {"capabilities": {}, "expiresInMs": DISCOVERY_TTL_MS}
    return {
        "capabilities": {
            endpoint: {label: {"efforts": efforts, "mandatory": False} for label in option_labels(found.options.models)}
        },
        "expiresInMs": DISCOVERY_TTL_MS,
    }


@router.get("/endpoints")
async def endpoints() -> dict[str, dict[str, Any]]:
    """Return the endpoint map shape used by LibreChat's data provider."""
    endpoint_types = {"codex": "openAI", "dsh": "openAI", "claude-code": "anthropic"}
    result: dict[str, dict[str, Any]] = {}
    for index, spec in enumerate(_ordered_provider_specs()):
        config = _endpoint_config(spec, endpoint_types.get(spec.key, "custom"))
        config["order"] = index
        result[spec.key] = config
    result["agents"] = {
        "name": "agents",
        "order": 100,
        "type": "openAI",
        "capabilities": _CLIENT_AGENT_CAPABILITIES,
        "disableBuilder": False,
        "customParams": {
            "defaultParamsEndpoint": "openAI",
            "reasoningFormat": "reasoning_effort",
            "paramDefinitions": [_REASONING_PARAM_DEFINITION],
        },
    }
    return result


@router.get("/models")
async def models(endpoint: str | None = Query(default=None)) -> dict[str, list[str]]:
    """The models each enabled provider's agent offers, by label (see ``option_label``); none for one that cannot be reached."""
    wanted = [spec.key for spec in default_registry().enabled() if endpoint is None or spec.key == endpoint]
    found = await asyncio.gather(*(default_discovery().capabilities(key) for key in wanted))
    return {key: option_labels(caps.options.models) if caps else [] for key, caps in zip(wanted, found, strict=True)}


def _ordered_provider_specs() -> list[Any]:
    """Return enabled providers with the configured default first."""
    specs = list(default_registry().enabled())
    default_provider = settings.ACP_DEFAULT_PROVIDER
    return sorted(specs, key=lambda spec: spec.key != default_provider)


@router.get("/user")
async def user(principal: CurrentPrincipalDep, db: AsyncSessionDep) -> dict[str, Any]:
    current = await crud_users.get(db=db, id=principal.user_id, is_deleted=False)
    if current is None:
        raise ResourceNotFoundError("User not found")
    return {
        key: current.get(key)
        for key in ("id", "name", "username", "email", "profile_image_url", "is_superuser")
        if key in current
    } | {"role": "ADMIN" if current.get("is_superuser") else "USER"}
