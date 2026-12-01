import json

from fastapi import APIRouter, Body

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.exceptions import ValidationError
from ..common.pagination import IntIdDep
from .dependencies import MCPServiceDep
from .schemas import MCPBindingCreate, MCPBindingRead, MCPServerCreate, MCPServerRead, MCPToolCall

router = APIRouter(tags=["MCP"])


def _server_read(server) -> MCPServerRead:
    return MCPServerRead(
        id=server.id,
        created_by=server.created_by,
        name=server.name,
        transport=server.transport,
        endpoint=server.endpoint,
        config=json.loads(server.config_json),
        enabled=server.enabled,
        created_at=server.created_at,
    )


def _native_server(server) -> dict[str, object]:
    config = json.loads(server.config_json)
    if not isinstance(config, dict):
        config = {}
    return {
        **config,
        "serverName": server.name,
        "dbId": str(server.id),
        "effectivePermissions": 15,
        "enabled": server.enabled,
        "transport": server.transport,
        "endpoint": server.endpoint,
    }


def _server_values(body: dict[str, object]) -> MCPServerCreate:
    config = body.get("config")
    config = dict(config) if isinstance(config, dict) else {}
    name = body.get("name") or config.get("title")
    endpoint = body.get("endpoint") or config.get("url")
    transport = body.get("transport")
    if transport is None:
        transport = "sse" if config.get("type") == "sse" else "http"
    if not isinstance(name, str) or not name.strip() or not isinstance(endpoint, str) or not endpoint.strip():
        raise ValidationError("MCP server name and endpoint are required")
    return MCPServerCreate(
        name=name.strip(),
        transport=transport,
        endpoint=endpoint.strip(),
        config=config,
    )


async def _resolve_server_id(server_id: str, user_id: int, db: AsyncSessionDep, service: MCPServiceDep) -> int:
    if server_id.isdigit():
        return int(server_id)
    for server in await service.list_servers(user_id, db):
        if server.name == server_id:
            return server.id
    raise ValidationError("MCP server not found")


@router.get("/servers")
async def list_servers(principal: CurrentPrincipalDep, db: AsyncSessionDep, service: MCPServiceDep) -> dict[str, object]:
    return {server.name: _native_server(server) for server in await service.list_servers(principal.user_id, db)}


@router.post("/servers", status_code=201)
async def create_server(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: MCPServiceDep,
    body: dict[str, object] = Body(default_factory=dict),
) -> dict[str, object]:
    server = await service.create_server(_server_values(body), principal.user_id, db)
    return {**_server_read(server).model_dump(), **_native_server(server)}


@router.patch("/servers/{server_id}")
async def update_server(
    server_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: MCPServiceDep,
    body: dict[str, object] = Body(default_factory=dict),
) -> dict[str, object]:
    numeric_id = await _resolve_server_id(server_id, principal.user_id, db, service)
    server = await service.update_server(numeric_id, body, principal.user_id, db)
    return {**_server_read(server).model_dump(), **_native_server(server)}


@router.delete("/servers/{server_id}")
async def delete_server(
    server_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: MCPServiceDep,
) -> dict[str, bool]:
    numeric_id = await _resolve_server_id(server_id, principal.user_id, db, service)
    await service.delete_server(numeric_id, principal.user_id, db)
    return {"success": True}


@router.post("/servers/{server_id}/validate")
async def validate_server(
    server_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: MCPServiceDep
) -> dict[str, object]:
    return await service.validate(server_id, principal.user_id, db)


@router.get("/servers/{server_id}/tools")
async def list_tools(
    server_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: MCPServiceDep
) -> dict[str, object]:
    return {"server_id": server_id, "tools": await service.list_tools(server_id, principal.user_id, db)}


@router.post("/servers/{server_id}/tools/call")
async def call_tool(
    server_id: IntIdDep,
    values: MCPToolCall,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: MCPServiceDep,
) -> dict[str, object]:
    result = await service.call_tool(
        server_id,
        principal.user_id,
        values.name,
        values.arguments,
        db,
        project_id=values.project_id,
    )
    return {"server_id": server_id, "name": values.name, "result": result}


@router.post("/bindings", response_model=MCPBindingRead, status_code=201)
async def bind_server(
    values: MCPBindingCreate, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: MCPServiceDep
) -> MCPBindingRead:
    binding = await service.bind(values, principal.user_id, db)
    return MCPBindingRead.model_validate(binding, from_attributes=True)
