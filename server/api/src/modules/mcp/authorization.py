"""Per-account MCP credentials, authorization-code exchange with PKCE, and explicit revocation."""

import base64
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal, overload
from urllib.parse import urlencode

import httpx2
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import settings
from ..common.schemas import EncodableText
from .guarded_client import guarded_client
from .models import McpAuthorization, McpVersion
from .sealing import Secrets, merge_patch, seal_secrets, unseal_secrets
from .server_schemas import SecretName, _bounded
from .urls import public_endpoint


class AuthorizationStatus(BaseModel):
    state: Literal["disconnected", "configured", "authorizing", "connected", "expired", "revoked"]
    retry_revocation: bool = False
    discovery: dict | None = None
    has_staged: bool = False
    expires_at: datetime | None = None


class SecretStage(EncodableText):
    model_config = ConfigDict(extra="forbid")
    env: dict[SecretName, str | None] | None = Field(default=None, repr=False)
    headers: dict[SecretName, str | None] | None = Field(default=None, repr=False)

    @field_validator("env", "headers")
    @classmethod
    def bounded(cls, values: dict[str, str | None] | None) -> dict[str, str | None] | None:
        if values is None:
            raise ValueError("Send a mapping of names to values.")
        _bounded(values)
        return values


class AuthorizationStart(EncodableText):
    authorization_url: str = Field(repr=False)


def callback_uri(server_id: int, version_id: int) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/api/mcp/servers/{server_id}/versions/{version_id}/oauth/callback"


@overload
async def account_auth(db: AsyncSession, user_id: int, version: int, *, lock: Literal[True]) -> McpAuthorization: ...


@overload
async def account_auth(
    db: AsyncSession, user_id: int, version: int, *, lock: Literal[False] = False
) -> McpAuthorization | None: ...


async def account_auth(db: AsyncSession, user_id: int, version: int, *, lock: bool = False) -> McpAuthorization | None:
    query = select(McpAuthorization).where(McpAuthorization.user_id == user_id, McpAuthorization.version_id == version)
    if lock:
        await db.execute(
            insert(McpAuthorization)
            .values(user_id=user_id, version_id=version, status="disconnected", created_at=datetime.now(UTC))
            .on_conflict_do_nothing(index_elements=["version_id", "user_id"])
        )
        query = query.with_for_update()
    return await db.scalar(query)


def status(row: McpAuthorization | None) -> AuthorizationStatus:
    if row is None:
        return AuthorizationStatus(state="disconnected")
    state = row.status
    now = datetime.now(UTC)
    if row.pending_until and row.pending_until > now and row.verifier:
        state = "authorizing"
    elif row.expires_at and row.expires_at <= now:
        state = "expired"
    return AuthorizationStatus(
        state=state,
        expires_at=row.expires_at,
        has_staged=bool(row.staged),
        discovery=row.discovery,
        retry_revocation=row.status == "revoked" and bool(row.active),
    )


def credentials(row: McpAuthorization | None, config: dict, defaults: Secrets, master: str) -> Secrets | None:
    if row and (row.status == "revoked" or (row.expires_at and row.expires_at <= datetime.now(UTC))):
        return None
    if row and row.active:
        return unseal_secrets(master, row.active)
    return None if config.get("oauth") else defaults


async def grants_available(db: AsyncSession, owner_id: int, injected: list[dict]) -> bool:
    pins = {item["version_id"]: item.get("grant_revision", 0) for item in injected if item.get("version_id")}
    if not pins:
        return True
    grants = await db.scalars(
        select(McpAuthorization).where(McpAuthorization.version_id.in_(pins), McpAuthorization.user_id == owner_id)
    )
    now = datetime.now(UTC)
    present = {grant.version_id: grant for grant in grants}
    for version, revision in pins.items():
        grant = present.get(version)
        if grant is None:
            if revision:
                return False
            continue
        if grant.status == "revoked" or grant.grant_revision != revision or (grant.expires_at and grant.expires_at <= now):
            return False
    return True


def stage(row: McpAuthorization, definition: McpVersion, payload: SecretStage, master: str) -> None:
    section = "env" if definition.transport == "stdio" else "headers"
    if payload.model_fields_set != {section} or definition.config.get("oauth"):
        raise HTTPException(422, "Use the credential fields supported by this version.")
    envelope = row.staged or row.active or definition.secrets_ciphertext
    held = unseal_secrets(master, envelope) if envelope else {}
    row.staged = seal_secrets(master, merge_patch(held, {section: getattr(payload, section)}))


def activate(row: McpAuthorization) -> None:
    if row.staged is None:
        raise HTTPException(409, "There are no staged credentials.")
    row.grant_revision += 1
    row.discovery = None
    row.active, row.staged = row.staged, None
    row.status = "configured"
    row.expires_at = None


async def begin(row: McpAuthorization, definition: McpVersion, master: str) -> str:
    oauth = definition.config.get("oauth")
    if not oauth:
        raise HTTPException(422, "This version has no OAuth client configured.")
    await public_endpoint(oauth["authorization_endpoint"])
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    row.state_digest = hashlib.sha256(state.encode()).hexdigest()
    row.verifier = seal_secrets(master, {"pkce": {"verifier": verifier}})
    row.pending_until = datetime.now(UTC) + timedelta(minutes=10)
    params = {
        "client_id": oauth["client_id"],
        "response_type": "code",
        "redirect_uri": callback_uri(definition.server_id, definition.id),
        "state": state,
        "resource": definition.config["url"],
        "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(),
    }
    if oauth.get("scope"):
        params["scope"] = oauth["scope"]
    return f"{oauth['authorization_endpoint']}?{urlencode(params)}"


async def exchange(
    db: AsyncSession, row: McpAuthorization, definition: McpVersion, state: str, code: str | None, master: str
) -> None:
    if (
        not row.verifier
        or not row.pending_until
        or row.pending_until <= datetime.now(UTC)
        or not secrets.compare_digest(row.state_digest or "", hashlib.sha256(state.encode()).hexdigest())
    ):
        raise HTTPException(400, "Authorization expired or the callback state does not match.")
    verifier = unseal_secrets(master, row.verifier)["pkce"]["verifier"]
    row.verifier = row.state_digest = row.pending_until = None
    if code is None:
        await db.commit()
        return
    oauth = definition.config["oauth"]
    try:
        async with guarded_client() as client:
            response = await client.post(
                oauth["token_endpoint"],
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": oauth["client_id"],
                    "code_verifier": verifier,
                    "resource": definition.config["url"],
                    "redirect_uri": callback_uri(definition.server_id, definition.id),
                },
            )
            response.raise_for_status()
            payload = response.json()
        token = payload["access_token"]
        if not isinstance(token, str) or not token or len(token) > 16000 or payload.get("token_type", "").lower() != "bearer":
            raise ValueError
        ttl = int(payload["expires_in"]) if "expires_in" in payload else None
        row.expires_at = datetime.now(UTC) + timedelta(seconds=ttl) if ttl is not None else None
    except (httpx2.HTTPError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        await db.commit()
        raise HTTPException(422, "The provider did not issue usable credentials.") from exc
    row.active = seal_secrets(master, {"headers": {"Authorization": f"Bearer {token}"}})
    row.grant_revision += 1
    row.discovery = None
    row.status = "connected"
    await db.commit()


async def revoke(db: AsyncSession, row: McpAuthorization, definition: McpVersion, master: str) -> None:
    endpoint = definition.config.get("oauth", {}).get("revocation_endpoint")
    remote_failed = False
    if endpoint and row.active:
        token = unseal_secrets(master, row.active)["headers"]["Authorization"].removeprefix("Bearer ")
        try:
            async with guarded_client() as client:
                result = await client.post(
                    endpoint, data={"token": token, "client_id": definition.config["oauth"]["client_id"]}
                )
                result.raise_for_status()
        except httpx2.HTTPError:
            remote_failed = True
    row.grant_revision += 1
    row.discovery = None
    row.status = "revoked"
    if not remote_failed:
        row.active = None
    row.staged = row.verifier = row.state_digest = None
    row.expires_at = row.pending_until = None
    await db.commit()
    if remote_failed:
        raise HTTPException(502, "Local access was revoked. Retry to confirm revocation with the OAuth provider.")
