"""Reading and writing MCP servers and the places they are in force.

A write that touches a definition and its binding commits once, at the end of the operation.
Who may do what is decided in ``policy``, not here.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from . import policy
from .exceptions import (
    McpBindingNotFoundError,
    McpInvalidChangeError,
    McpNameTakenError,
    McpSecretsUnreadableError,
    McpServerNotFoundError,
)
from .models import McpBinding, McpServer, McpVersion
from .sealing import InvalidToken, Secrets, SecretsPatch, masked, merge_patch, seal_secrets, unseal_secrets
from .server_schemas import (
    McpBindingCreate,
    McpBindingRead,
    McpBindingUpdate,
    McpServerCreate,
    McpServerRead,
    McpServerUpdate,
    McpVersionRead,
)


def _config(payload: McpServerCreate) -> dict[str, Any]:
    """The connection settings of a definition, with no secret value in them."""
    if payload.transport == "stdio":
        return {"command": payload.command, "args": list(payload.args)}

    config: dict[str, Any] = {"url": payload.url}
    if payload.oauth is not None:
        config["oauth"] = payload.oauth.model_dump(exclude_none=True)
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
            "version_id": server.version_id,
            "oauth": config.get("oauth"),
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
    return or_(
        McpBinding.scope == "global",
        (McpBinding.scope == "user") & (McpBinding.user_id == user_id),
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

    async def _snapshot(self, server: McpServer, db: AsyncSession) -> None:
        number = await db.scalar(select(func.max(McpVersion.version)).where(McpVersion.server_id == server.id))
        version = McpVersion(
            server_id=server.id,
            version=(number or 0) + 1,
            transport=server.transport,
            config=dict(server.config),
            secrets_ciphertext=server.secrets_ciphertext,
        )
        db.add(version)
        await db.flush()
        server.version_id = version.id

    async def versions(self, server_id: int, user_id: int, db: AsyncSession) -> list[McpVersionRead]:
        await self._definition(server_id, user_id, db)
        rows = await db.scalars(select(McpVersion).where(McpVersion.server_id == server_id).order_by(McpVersion.version.desc()))
        return [McpVersionRead.model_validate(row, from_attributes=True) for row in rows]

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
        policy.require_binding_write(payload.scope, is_superuser)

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

        await self._snapshot(server, db)
        binding = McpBinding(
            mcp_server_id=server.id,
            scope=payload.scope,
            name=payload.name,
            user_id=user_id if payload.scope == "user" else None,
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
        await db.refresh(server, with_for_update=True)
        if server.is_deleted:
            raise McpServerNotFoundError()
        sent = payload.model_fields_set
        stdio = server.transport == "stdio"

        remote_only = {"url", "timeout", "headers", "oauth"} & sent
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

        if "oauth" in sent:
            if payload.oauth:
                config["oauth"] = payload.oauth.model_dump(exclude_none=True)
            else:
                config.pop("oauth", None)
        if config.get("oauth") and (not config["url"].startswith("https://") or server.secrets_ciphertext):
            raise McpInvalidChangeError()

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
        await self._snapshot(server, db)
        server.updated_at = datetime.now(UTC)
        await self._commit(db)
        await db.refresh(server)
        grouped = await _bindings_by_server(db, user_id, [server.id])

        return _read(server, grouped.get(server.id, []), master)

    async def remove(self, server_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> None:
        """Delete a definition, with every binding of it, in one transaction; a binding is not soft deleted."""
        server = await self._definition(server_id, user_id, db)
        policy.require_definition_write(server.created_by, user_id, is_superuser)

        await db.refresh(server, with_for_update=True)
        if server.is_deleted:
            raise McpServerNotFoundError()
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
        """Put a server in force in one more scope; a global binding requires permission to change the definition."""
        server = await self._definition(server_id, user_id, db)
        policy.require_binding_write(payload.scope, is_superuser)
        if payload.scope != "user":
            policy.require_definition_write(server.created_by, user_id, is_superuser)

        db.add(
            McpBinding(
                mcp_server_id=server.id,
                scope=payload.scope,
                name=server.name,
                user_id=user_id if payload.scope == "user" else None,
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

        policy.require_binding_write(binding.scope, is_superuser)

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
