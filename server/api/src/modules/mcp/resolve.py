"""The MCP servers a new conversation starts with.

The caller's own servers and the global ones are merged by name, the caller's winning, and only
bindings switched on count. What comes out is plain data fixed at creation: the engine's
``mcp_config`` with the secret values in place, and a record of what was injected, with no secret
in it, for the conversation to keep.
"""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..common.resource_selection import InvalidResourceSelection, ResourcePin
from .authorization import credentials
from .models import McpAuthorization, McpBinding, McpServer, McpVersion
from .sealing import InvalidToken, unseal_secrets

LAYER_RANK = {"global": 0, "user": 1}


@dataclass(frozen=True)
class Resolved:
    """What to hand the engine, and what to remember about it."""

    mcp_config: dict[str, dict[str, Any]] = field(default_factory=dict)
    injected: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)


def _entry(server: McpServer | McpVersion, secrets: dict[str, dict[str, str]]) -> dict[str, Any]:
    config = server.config
    if server.transport == "stdio":
        entry: dict[str, Any] = {"command": config["command"], "args": list(config.get("args", []))}
        if secrets.get("env"):
            entry["env"] = dict(secrets["env"])

        return entry

    entry = {"url": config["url"], "transport": server.transport}
    if secrets.get("headers"):
        entry["headers"] = dict(secrets["headers"])
    if config.get("timeout") is not None:
        entry["timeout"] = config["timeout"]

    return entry


def _digest(entry: dict[str, Any]) -> str:
    """A hash of the entry, so a later look can tell a changed server from an unchanged one."""
    return hashlib.sha256(json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def resolve_for_session(
    db: AsyncSession, user_id: int, agent_kind: str, master: str, pins: list[ResourcePin] | None = None
) -> Resolved:
    """The servers the conversation of this account starts with, for this adapter.

    A server whose sealed values do not open is left out and reported, rather than started without them.
    """
    found = await db.execute(
        select(McpBinding, McpServer)
        .join(McpServer, McpServer.id == McpBinding.mcp_server_id)
        .where(
            McpServer.is_deleted.is_(False),
            (McpBinding.scope == "global") | ((McpBinding.scope == "user") & (McpBinding.user_id == user_id)),
        )
        .order_by(McpBinding.id)
    )

    chosen: dict[str, tuple[McpBinding, McpServer]] = {}
    for binding, server in found.all():
        held = chosen.get(binding.name)
        if held is None or LAYER_RANK[binding.scope] >= LAYER_RANK[held[0].scope]:
            chosen[binding.name] = (binding, server)

    chosen = {name: row for name, row in chosen.items() if row[0].enabled}
    explicit: dict[str, McpVersion] = {}
    if pins:
        rows = await db.execute(
            select(McpBinding, McpServer, McpVersion)
            .join(McpServer, McpServer.id == McpBinding.mcp_server_id)
            .join(McpVersion, McpVersion.server_id == McpServer.id)
            .where(
                McpServer.is_deleted.is_(False),
                McpVersion.id.in_([pin.version_id for pin in pins]),
                (McpBinding.scope == "global") | ((McpBinding.scope == "user") & (McpBinding.user_id == user_id)),
            )
            .order_by(McpBinding.scope)
        )
        available = {(s.id, v.id): (b, s, v) for b, s, v in rows.all()}
        for pin in pins:
            row = available.get((pin.resource_id, pin.version_id))
            if row is None or row[0].name in explicit:
                raise InvalidResourceSelection()
            binding, server, version = row
            chosen[binding.name] = binding, server
            explicit[binding.name] = version

    version_ids = [explicit[name].id if name in explicit else server.version_id for name, (_, server) in chosen.items()]
    grants = (
        {
            grant.version_id: grant
            for grant in await db.scalars(
                select(McpAuthorization).where(
                    McpAuthorization.user_id == user_id, McpAuthorization.version_id.in_(version_ids)
                )
            )
        }
        if version_ids
        else {}
    )
    config: dict[str, dict[str, Any]] = {}
    injected: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for name, (binding, server) in sorted(chosen.items()):
        definition = explicit.get(name) or server
        try:
            secrets = unseal_secrets(master, definition.secrets_ciphertext) if definition.secrets_ciphertext else {}
        except InvalidToken:
            if name in explicit:
                raise InvalidResourceSelection() from None
            skipped.append({"name": name, "reason": "its stored secret values can no longer be read"})
            continue

        version_id = explicit[name].id if name in explicit else server.version_id
        grant = grants.get(version_id) if version_id else None
        try:
            resolved = credentials(grant, definition.config, secrets, master)
        except InvalidToken:
            resolved = None
        if resolved is None:
            if name in explicit:
                raise InvalidResourceSelection()
            skipped.append({"name": name, "reason": "Authorization is missing, revoked or expired."})
            continue
        entry = _entry(definition, resolved)
        config[name] = entry
        injected.append(
            {
                "name": name,
                "mcp_server_id": server.id,
                "binding_id": binding.id,
                "version_id": version_id,
                "grant_revision": grant.grant_revision if grant else 0,
                "scope": binding.scope,
                "transport": server.transport,
                "hash": _digest(entry),
            }
        )

    return Resolved(mcp_config=config, injected=injected, skipped=skipped)
