"""Reading and writing MCP servers and the places they are in force.

A write that touches a definition and its binding commits once, at the end of the operation.
Who may do what is decided in ``policy``, not here.
"""

from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..project.models import Project, ProjectMember
from . import policy
from .exceptions import (
    McpBindingNotFoundError,
    McpInvalidChangeError,
    McpNameTakenError,
    McpNotTestableError,
    McpSecretsUnreadableError,
    McpServerNotFoundError,
)
from .models import McpBinding, McpServer
from .schemas import McpTestServer
from .sealing import InvalidToken, Secrets, SecretsPatch, masked, merge_patch, seal_secrets, unseal_secrets
from .server_schemas import (
    McpBindingCreate,
    McpBindingRead,
    McpBindingUpdate,
    McpServerCreate,
    McpServerRead,
    McpServerUpdate,
)


def _config(payload: McpServerCreate) -> dict[str, Any]:
    """The connection settings of a definition, with no secret value in them."""
    if payload.transport == "stdio":
        return {"command": payload.command, "args": list(payload.args)}

    config: dict[str, Any] = {"url": payload.url}
    if payload.timeout is not None:
        config["timeout"] = payload.timeout

    return config


def _binding_read(binding: McpBinding) -> McpBindingRead:
    return McpBindingRead.model_validate(binding, from_attributes=True)


def _read(server: McpServer, bindings: list[McpBinding], master: str) -> McpServerRead:
    """A server as the caller sees it: the names of its secrets, never a value."""
    shown: Secrets = {}
    if server.secrets_ciphertext:
        try:
            shown = masked(unseal_secrets(master, server.secrets_ciphertext))
        except InvalidToken:
            shown = {}

    config = server.config

    return McpServerRead.model_validate(
        {
            "id": server.id,
            "name": server.name,
            "transport": server.transport,
            "description": server.description,
            "command": config.get("command"),
            "args": config.get("args", []),
            "url": config.get("url"),
            "timeout": config.get("timeout"),
            "secrets": shown,
            "created_by": server.created_by,
            "created_at": server.created_at,
            "updated_at": server.updated_at,
            "bindings": [_binding_read(binding) for binding in bindings],
        }
    )


def _visible(user_id: int) -> Any:
    """The bindings a caller may see: everybody's, their own, and those of live projects they belong to."""
    member_of = (
        select(ProjectMember.project_id)
        .join(Project, Project.id == ProjectMember.project_id)
        .where(ProjectMember.user_id == user_id, Project.is_deleted.is_(False))
    )

    return or_(
        McpBinding.scope == "global",
        (McpBinding.scope == "user") & (McpBinding.user_id == user_id),
        (McpBinding.scope == "project") & McpBinding.project_id.in_(member_of),
    )


async def _bindings_by_server(
    db: AsyncSession, user_id: int, server_ids: list[int] | None = None
) -> dict[int, list[McpBinding]]:
    """The bindings the caller may see, grouped by server; a deleted definition has none."""
    query = (
        select(McpBinding)
        .join(McpServer, McpServer.id == McpBinding.mcp_server_id)
        .where(McpServer.is_deleted.is_(False), _visible(user_id))
        .order_by(McpBinding.id)
    )
    if server_ids is not None:
        query = query.where(McpBinding.mcp_server_id.in_(server_ids))

    grouped: dict[int, list[McpBinding]] = {}
    for binding in (await db.execute(query)).scalars():
        grouped.setdefault(binding.mcp_server_id, []).append(binding)

    return grouped


class McpService:
    """Everything a caller can do to an MCP server."""

    async def list_visible(self, user_id: int, db: AsyncSession, master: str) -> list[McpServerRead]:
        """The servers the caller can see through at least one binding, oldest first."""
        grouped = await _bindings_by_server(db, user_id)
        if not grouped:
            return []

        found = await db.execute(select(McpServer).where(McpServer.id.in_(list(grouped))).order_by(McpServer.id))

        return [_read(server, grouped[server.id], master) for server in found.scalars()]

    async def get_visible(self, server_id: int, user_id: int, db: AsyncSession, master: str) -> McpServerRead:
        """One server, or 404 when no binding of it is one the caller may see."""
        grouped = await _bindings_by_server(db, user_id, [server_id])
        server = await db.get(McpServer, server_id)
        if server is None or server.is_deleted or server_id not in grouped:
            raise McpServerNotFoundError()

        return _read(server, grouped[server_id], master)

    async def create(
        self, payload: McpServerCreate, user_id: int, is_superuser: bool, db: AsyncSession, master: str
    ) -> McpServerRead:
        """Define a server and put it in force in one scope, in one transaction."""
        await policy.require_binding_write(db, payload.scope, user_id, is_superuser, payload.project_id)

        secrets: Secrets = {
            section: dict(values) for section, values in (("env", payload.env), ("headers", payload.headers)) if values
        }
        server = McpServer(
            name=payload.name,
            created_by=user_id,
            transport=payload.transport,
            description=payload.description,
            config=_config(payload),
            secrets_ciphertext=seal_secrets(master, secrets) if secrets else None,
        )
        db.add(server)
        await db.flush()

        binding = McpBinding(
            mcp_server_id=server.id,
            scope=payload.scope,
            name=payload.name,
            user_id=user_id if payload.scope == "user" else None,
            project_id=payload.project_id,
            enabled=payload.enabled,
        )
        db.add(binding)
        try:
            await db.commit()
        except IntegrityError as collision:
            await db.rollback()
            raise McpNameTakenError() from collision

        await db.refresh(server)
        await db.refresh(binding)

        return _read(server, [binding], master)

    async def _definition(self, server_id: int, user_id: int, db: AsyncSession) -> McpServer:
        """The live definition, when the caller sees one of its bindings; otherwise 404."""
        grouped = await _bindings_by_server(db, user_id, [server_id])
        server = await db.get(McpServer, server_id)
        if server is None or server.is_deleted or server_id not in grouped:
            raise McpServerNotFoundError()

        return server

    async def test_target(self, server_id: int, user_id: int, db: AsyncSession, master: str) -> McpTestServer:
        """What to connect to for a stored remote server, its header values opened; never returned to a client."""
        server = await self._definition(server_id, user_id, db)
        if server.transport == "stdio":
            raise McpNotTestableError()

        try:
            held = unseal_secrets(master, server.secrets_ciphertext) if server.secrets_ciphertext else {}
        except InvalidToken as unreadable:
            raise McpSecretsUnreadableError() from unreadable

        try:
            return McpTestServer(type=server.transport, url=server.config["url"], headers=held.get("headers", {}))
        except ValidationError as unfit:
            raise McpNotTestableError() from unfit

    async def _commit(self, db: AsyncSession) -> None:
        """Commit; the only other unique value is a name within a scope, so a collision here is a taken name."""
        try:
            await db.commit()
        except IntegrityError as collision:
            await db.rollback()
            raise McpNameTakenError() from collision

    async def change(
        self,
        server_id: int,
        payload: McpServerUpdate,
        user_id: int,
        is_superuser: bool,
        db: AsyncSession,
        master: str,
    ) -> McpServerRead:
        """Change a definition: its creator or an administrator only; a rename follows into its bindings."""
        server = await self._definition(server_id, user_id, db)
        policy.require_definition_write(server.created_by, user_id, is_superuser)
        sent = payload.model_fields_set
        stdio = server.transport == "stdio"

        remote_only = {"url", "timeout", "headers"} & sent
        local_only = {"command", "args", "env"} & sent
        if (stdio and remote_only) or (not stdio and local_only):
            raise McpInvalidChangeError()

        config = dict(server.config)
        for field in ("command", "url", "timeout"):
            if field in sent:
                if getattr(payload, field) is None:
                    raise McpInvalidChangeError()
                config[field] = getattr(payload, field)
        if "args" in sent:
            config["args"] = list(payload.args or [])

        if sent & {"env", "headers"}:
            try:
                held = unseal_secrets(master, server.secrets_ciphertext) if server.secrets_ciphertext else {}
            except InvalidToken as unreadable:
                await db.rollback()
                raise McpSecretsUnreadableError() from unreadable
            patch: SecretsPatch = {
                section: dict(values)
                for section, values in (("env", payload.env), ("headers", payload.headers))
                if values is not None
            }
            merged = merge_patch(held, patch)
            server.secrets_ciphertext = seal_secrets(master, merged) if merged else None

        if "description" in sent:
            server.description = payload.description
        if payload.name is not None and payload.name != server.name:
            server.name = payload.name
            try:
                await db.execute(update(McpBinding).where(McpBinding.mcp_server_id == server.id).values(name=payload.name))
            except IntegrityError as collision:
                await db.rollback()
                raise McpNameTakenError() from collision

        server.config = config
        server.updated_at = datetime.now(UTC)
        await self._commit(db)
        await db.refresh(server)
        grouped = await _bindings_by_server(db, user_id, [server.id])

        return _read(server, grouped.get(server.id, []), master)

    async def remove(self, server_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> None:
        """Delete a definition, with every binding of it, in one transaction; a binding is not soft deleted."""
        server = await self._definition(server_id, user_id, db)
        policy.require_definition_write(server.created_by, user_id, is_superuser)

        await db.execute(delete(McpBinding).where(McpBinding.mcp_server_id == server.id))
        server.is_deleted = True
        server.deleted_at = datetime.now(UTC)
        await db.commit()

    async def bind(
        self,
        server_id: int,
        payload: McpBindingCreate,
        user_id: int,
        is_superuser: bool,
        db: AsyncSession,
        master: str,
    ) -> McpServerRead:
        """Put a server in force in one more scope; a project or global binding takes only a definition of the caller's."""
        server = await self._definition(server_id, user_id, db)
        await policy.require_binding_write(db, payload.scope, user_id, is_superuser, payload.project_id)
        if payload.scope != "user":
            policy.require_definition_write(server.created_by, user_id, is_superuser)

        db.add(
            McpBinding(
                mcp_server_id=server.id,
                scope=payload.scope,
                name=server.name,
                user_id=user_id if payload.scope == "user" else None,
                project_id=payload.project_id,
                enabled=payload.enabled,
            )
        )
        await self._commit(db)
        await db.refresh(server)
        grouped = await _bindings_by_server(db, user_id, [server.id])

        return _read(server, grouped.get(server.id, []), master)

    async def _binding(self, binding_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> McpBinding:
        """A binding the caller may see and write; one they may not see answers 404, one they see but may not write 403."""
        binding = await db.get(McpBinding, binding_id)
        if binding is None:
            raise McpBindingNotFoundError()

        grouped = await _bindings_by_server(db, user_id, [binding.mcp_server_id])
        if binding.id not in {seen.id for seen in grouped.get(binding.mcp_server_id, [])}:
            raise McpBindingNotFoundError()

        await policy.require_binding_write(db, binding.scope, user_id, is_superuser, binding.project_id)

        return binding

    async def switch(
        self, binding_id: int, payload: McpBindingUpdate, user_id: int, is_superuser: bool, db: AsyncSession
    ) -> McpBindingRead:
        """Switch a binding on or off; the server keeps its whole configuration."""
        binding = await self._binding(binding_id, user_id, is_superuser, db)
        binding.enabled = payload.enabled
        binding.updated_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(binding)

        return _binding_read(binding)

    async def unbind(self, binding_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> None:
        """Take a server out of one scope; the definition and its other bindings stay."""
        binding = await self._binding(binding_id, user_id, is_superuser, db)
        await db.delete(binding)
        await db.commit()
