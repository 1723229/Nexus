import json
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import get_settings
from ..common.exceptions import PermissionDeniedError, ResourceExistsError, ResourceNotFoundError, ValidationError
from ..project.service import ProjectService
from .credentials import CredentialError, apply_update, reveal, seal, unseal
from .models import MCPBinding, MCPServer
from .policy import allowed_stdio_commands, can_manage_mcp_binding
from .runtime import MCPRuntime
from .schemas import MCPBindingCreate, MCPServerCreate


def _text(value: object) -> str | None:
    """A non-empty, trimmed string, or None."""
    return value.strip() or None if isinstance(value, str) else None


def _stored_config(server: MCPServer) -> dict[str, Any]:
    try:
        config = json.loads(server.config_json)
    except json.JSONDecodeError:
        return {}
    return config if isinstance(config, dict) else {}


def _check_stdio(transport: str, config: Mapping[str, Any], endpoint: str) -> None:
    """A stdio server runs a command on this host, so only a command the deployment allows may be configured."""
    if transport != "stdio":
        return
    command = config.get("command") or endpoint
    if not isinstance(command, str) or command not in allowed_stdio_commands(get_settings().MCP_STDIO_COMMANDS):
        raise ValidationError("This MCP stdio command is not allowed on this server")


def _split(config: Mapping[str, Any], current: Mapping[str, Any], secrets: Mapping[str, Any]) -> tuple[str, str]:
    """The config to store, with no credential value in it, and the credentials sealed."""
    try:
        public, kept = apply_update(config, current, secrets)
    except CredentialError as error:
        raise ValidationError(str(error)) from error
    return json.dumps(public, ensure_ascii=False), seal(kept)


class MCPService:
    def __init__(self, projects: ProjectService | None = None, runtime: MCPRuntime | None = None) -> None:
        self.projects = projects or ProjectService()
        self.runtime = runtime or MCPRuntime()

    async def create_server(self, values: MCPServerCreate, user_id: int, db: AsyncSession) -> MCPServer:
        _check_stdio(values.transport, values.config, values.endpoint)
        config_json, secrets_ciphertext = _split(values.config, {}, {})
        server = MCPServer(
            created_by=user_id,
            name=values.name,
            transport=values.transport,
            endpoint=values.endpoint,
            config_json=config_json,
            secrets_ciphertext=secrets_ciphertext,
        )
        db.add(server)
        try:
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ResourceExistsError("You already have an MCP server with this name") from error
        await db.refresh(server)
        return server

    async def list_servers(self, user_id: int, db: AsyncSession) -> list[MCPServer]:
        result = await db.execute(select(MCPServer).where(MCPServer.created_by == user_id).order_by(MCPServer.id))
        return list(result.scalars().all())

    async def update_server(
        self,
        server_id: int,
        values: dict[str, object],
        user_id: int,
        db: AsyncSession,
    ) -> MCPServer:
        server = await self._owned_server(server_id, user_id, db)
        name = _text(values.get("name"))
        transport = _text(values.get("transport"))
        endpoint = _text(values.get("endpoint"))
        config = values.get("config")
        new_config = config if isinstance(config, dict) else None
        stored = _stored_config(server)
        connection_changed = transport is not None or endpoint is not None or new_config is not None
        if connection_changed:
            _check_stdio(
                transport or server.transport,
                new_config if new_config is not None else stored,
                endpoint or server.endpoint,
            )
        if name:
            server.name = name
        if transport:
            server.transport = transport
        if endpoint:
            server.endpoint = endpoint
        if new_config is not None:
            server.config_json, server.secrets_ciphertext = _split(new_config, stored, self._secrets(server))
        enabled = values.get("enabled")
        if isinstance(enabled, bool):
            server.enabled = enabled
        if connection_changed:
            # What was learned from the old connection (tools, status) says nothing about the new one.
            server.runtime_json = "{}"
        try:
            if name:
                await db.execute(update(MCPBinding).where(MCPBinding.server_id == server.id).values(server_name=server.name))
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ResourceExistsError("That name is already used by another MCP server") from error
        await db.refresh(server)
        return server

    async def delete_server(self, server_id: int, user_id: int, db: AsyncSession) -> None:
        server = await self._owned_server(server_id, user_id, db)
        await db.delete(server)
        await db.commit()

    async def bind(self, values: MCPBindingCreate, user_id: int, db: AsyncSession) -> MCPBinding:
        role = await self.projects.role_for_user(values.project_id, user_id, db)
        if not can_manage_mcp_binding(role.value):
            raise PermissionDeniedError("Only project owners and editors may bind MCP servers")
        server = await db.scalar(select(MCPServer).where(MCPServer.id == values.server_id, MCPServer.created_by == user_id))
        if server is None:
            raise ResourceNotFoundError("MCP server not found")
        same_name = await db.scalar(
            select(MCPBinding.server_id).where(
                MCPBinding.project_id == values.project_id, MCPBinding.server_name == server.name
            )
        )
        if same_name is not None and same_name != server.id:
            raise ResourceExistsError("A different MCP server with this name is already bound to this project")
        binding = MCPBinding(
            project_id=values.project_id, server_id=values.server_id, server_name=server.name, created_by=user_id
        )
        db.add(binding)
        try:
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ResourceExistsError("MCP server is already bound to this project") from error
        await db.refresh(binding)
        return binding

    async def validate(self, server_id: int, user_id: int, db: AsyncSession) -> dict[str, object]:
        server = await self._owned_server(server_id, user_id, db)
        result = await self.runtime.validate(self._runtime_server(server))
        await self._store_runtime(server, result, db)
        return {"server_id": server.id, **result}

    async def list_tools(self, server_id: int, user_id: int, db: AsyncSession) -> list[dict[str, object]]:
        server = await self._owned_server(server_id, user_id, db)
        try:
            cached = json.loads(server.runtime_json)
        except (TypeError, json.JSONDecodeError):
            cached = {}
        if isinstance(cached, dict) and isinstance(cached.get("tools"), list):
            return [tool for tool in cached["tools"] if isinstance(tool, dict)]
        try:
            tools = await self.runtime.list_tools(self._runtime_server(server))
        except Exception as error:
            await self._store_runtime(
                server,
                {"status": "error", "error": self.runtime._safe_error(error)},
                db,
            )
            raise
        runtime = cached if isinstance(cached, dict) else {}
        runtime["tools"] = tools
        runtime["status"] = "connected"
        server.runtime_json = json.dumps(runtime, ensure_ascii=False)
        await db.commit()
        return tools

    async def call_tool(
        self,
        server_id: int,
        user_id: int,
        name: str,
        arguments: Mapping[str, object] | None,
        db: AsyncSession,
        project_id: int | None = None,
    ) -> dict[str, object]:
        server = await self._owned_server(server_id, user_id, db)
        if project_id is not None:
            role = await self.projects.role_for_user(project_id, user_id, db)
            if not can_manage_mcp_binding(role.value):
                raise PermissionDeniedError("Only project owners and editors may use MCP servers")
            bound = await db.scalar(
                select(MCPBinding).where(MCPBinding.project_id == project_id, MCPBinding.server_id == server_id)
            )
            if bound is None:
                raise PermissionDeniedError("MCP server is not bound to this project")
        return await self.runtime.call_tool(self._runtime_server(server), name, arguments)

    async def _owned_server(self, server_id: int, user_id: int, db: AsyncSession) -> MCPServer:
        server = await db.scalar(select(MCPServer).where(MCPServer.id == server_id, MCPServer.created_by == user_id))
        if server is None:
            raise ResourceNotFoundError("MCP server not found")
        return server

    @staticmethod
    def _secrets(server: MCPServer) -> dict[str, Any]:
        try:
            return unseal(server.secrets_ciphertext)
        except CredentialError as error:
            raise ValidationError(str(error)) from error

    @staticmethod
    def _runtime_server(server: MCPServer) -> dict[str, object]:
        """The server as the runtime uses it: the stored config with its credentials put back."""
        try:
            config = reveal(_stored_config(server), unseal(server.secrets_ciphertext))
        except CredentialError as error:
            raise ValidationError(str(error)) from error
        return {"transport": server.transport, "endpoint": server.endpoint, "config": config}

    @staticmethod
    async def _store_runtime(server: MCPServer, result: Mapping[str, object], db: AsyncSession) -> None:
        try:
            runtime = json.loads(server.runtime_json)
        except (TypeError, json.JSONDecodeError):
            runtime = {}
        if not isinstance(runtime, dict):
            runtime = {}
        runtime.update(result)
        server.runtime_json = json.dumps(runtime, ensure_ascii=False)
        await db.commit()
