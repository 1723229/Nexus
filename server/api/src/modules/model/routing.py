"""Scoped model resources and the single policy governing new executions."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..conversation.exceptions import PersonalCredentialsUnreadableError, PlatformCredentialsUnreadableError
from ..conversation.models import Conversation
from ..mcp.authorization import grants_available
from ..user.models import User
from .adapters import ADAPTERS, Adapter
from .models import ExecutionPolicy, ModelProvider, ModelRoute
from .resolver import Credential
from .sealing import InvalidToken, unseal

ROUTING_LOCK = 7265019
GLOBAL = "global"
PROBE_TTL = timedelta(minutes=30)


async def lock(db: AsyncSession) -> None:
    # Includes first writes to a scope, when there is no policy row to lock yet.
    await db.execute(select(func.pg_advisory_xact_lock(ROUTING_LOCK)))


def scope_key(owner: int | None) -> str:
    return GLOBAL if owner is None else f"user:{owner}"


async def policy(db: AsyncSession, owner: int | None) -> ExecutionPolicy:
    key = scope_key(owner)
    row = await db.get(ExecutionPolicy, key, populate_existing=True)
    return row or ExecutionPolicy(scope_key=key, executor_id="claude-code" if owner is None else None)


def check_revision(actual: int, expected: int) -> None:
    if actual != expected:
        raise HTTPException(409, "Configuration changed. Reload and retry.")


def adapter_for(protocol: str, executor_id: str | None) -> Adapter:
    adapter = ADAPTERS.get(executor_id or "")
    if adapter is None or adapter.protocol != protocol:
        raise HTTPException(
            409,
            "The platform policy does not support this provider protocol. Refresh the list and choose a compatible provider.",
        )
    return adapter


def check_owner(owner: int | None, user_id: int, admin: bool) -> None:
    if owner is None and not admin:
        raise HTTPException(403, "Administrator access is required.")
    if owner is not None and owner != user_id:
        raise HTTPException(404, "Resource not found.")


async def provider_for(db: AsyncSession, provider_id: int, user_id: int, admin: bool) -> ModelProvider:
    provider = await db.get(ModelProvider, provider_id, populate_existing=True)
    if provider is None or provider.revoked:
        raise HTTPException(404, "Provider not found.")
    check_owner(provider.owner_id, user_id, admin)
    return provider


async def route_for(db: AsyncSession, route_id: int, user_id: int, admin: bool) -> tuple[ModelRoute, ModelProvider]:
    route = await db.get(ModelRoute, route_id, populate_existing=True)
    if route is None or route.revoked:
        raise HTTPException(404, "Route not found.")
    return route, await provider_for(db, route.provider_id, user_id, admin)


def verified(route: ModelRoute, provider: ModelProvider, executor_id: str | None) -> bool:
    return bool(
        executor_id
        and route.tested_executor == executor_id
        and route.tested_at is not None
        and route.tested_provider_revision == provider.credential_revision
        and not provider.revoked
        and not route.revoked
    )


def fresh(route: ModelRoute) -> bool:
    return bool(route.tested_at and datetime.now(UTC) - PROBE_TTL <= route.tested_at <= datetime.now(UTC))


def credential(provider: ModelProvider, model: str | None, master: str) -> Credential:
    endpoint = provider.base_url
    if endpoint and provider.protocol == "anthropic-messages":
        # Claude appends /v1/messages itself, including at a custom relay.
        endpoint = endpoint.removesuffix("/v1")
    elif endpoint and provider.protocol == "openai-responses" and not urlsplit(endpoint).path:
        endpoint += "/v1"
    try:
        key = unseal(master, provider.api_key_ciphertext)
    except InvalidToken as exc:
        if provider.owner_id is None:
            raise PlatformCredentialsUnreadableError() from exc
        raise PersonalCredentialsUnreadableError() from exc
    return Credential(api_key=key, base_url=endpoint or None, model=model)


@dataclass(frozen=True)
class Selection:
    route: ModelRoute
    provider: ModelProvider
    executor: Adapter
    policy_revision: int

    def snapshot(self) -> dict:
        return {
            "provider_id": self.provider.id,
            "provider_revision": self.provider.revision,
            "route_id": self.route.id,
            "route_revision": self.route.revision,
            "policy_revision": self.policy_revision,
            "executor_id": self.executor.id,
            "model": self.route.model,
            "protocol": self.provider.protocol,
        }


async def choose(db: AsyncSession, user_id: int) -> Selection | None:
    shared = await policy(db, None)
    own = await policy(db, user_id)
    for candidate, owner in ((own, user_id), (shared, None)):
        if candidate.active_route_id is None:
            continue
        row = (
            await db.execute(
                select(ModelRoute, ModelProvider)
                .join(ModelProvider)
                .where(ModelRoute.id == candidate.active_route_id, ModelProvider.owner_id == owner)
            )
        ).first()
        if row and verified(row[0], row[1], shared.executor_id):
            return Selection(row[0], row[1], adapter_for(row[1].protocol, shared.executor_id), shared.revision)
        # A personal billing choice survives policy changes until the owner releases it.
        return None
    return None


async def pin_available(db: AsyncSession, conversation_id: str) -> bool:
    """Historical reads survive revocation. A new turn must still have its original grant."""
    found = (
        await db.execute(
            select(Conversation.execution_snapshot, Conversation.owner_id, Conversation.injected["mcp"])
            .join(User, User.id == Conversation.owner_id)
            .where(Conversation.id == conversation_id, Conversation.is_deleted.is_(False), User.is_deleted.is_(False))
        )
    ).one_or_none()
    if found is None or not found[0]:
        return False
    snapshot, owner_id, servers = cast("tuple[dict, int, list[dict] | None]", found)
    if not isinstance(snapshot, dict) or not all(
        type(snapshot.get(key)) is int for key in ("route_id", "provider_id", "provider_revision")
    ):
        return False
    if not await grants_available(db, owner_id, servers or []):
        return False
    return bool(
        await db.scalar(
            select(ModelRoute.id)
            .join(ModelProvider)
            .where(
                ModelRoute.id == snapshot["route_id"],
                ModelProvider.id == snapshot["provider_id"],
                ModelProvider.revoked.is_(False),
                ModelRoute.revoked.is_(False),
                ModelProvider.credential_revision <= snapshot["provider_revision"],
            )
        )
    )
