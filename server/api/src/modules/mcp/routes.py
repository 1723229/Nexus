"""The MCP servers an account defines and puts in force, and the connection test.

A response never carries a secret value: it names the env and header entries, each shown as a mask. A
credential that carries a scope may read but not write, because a server definition is a command or an
address the agent will run or call.
"""

import time
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.auth.deps import CurrentPrincipalDep, a_redirect_a_link_can_carry
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.config.settings import settings
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import MAX_INTEGER_ID
from ..gateway.throttle import costly
from ..sandbox.profile_service import SandboxProfileService
from . import authorization as auth
from .exceptions import McpSecretsUnreadableError, ScopedCredentialCannotWriteMcpError
from .models import McpVersion
from .probe import probe
from .schemas import DEFAULT_TEST_TIMEOUT, McpTestRequest, McpTestResponse, McpTestServer
from .sealing import InvalidToken, unseal_secrets
from .server_schemas import (
    McpBindingCreate,
    McpBindingRead,
    McpBindingUpdate,
    McpServerCreate,
    McpServerRead,
    McpServerUpdate,
    McpStoredTestRequest,
    McpVersionRead,
)
from .service import McpService
from .stdio_discovery import discover
from .urls import public_endpoint

ServerIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="MCP server ID")]
VersionIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="MCP version ID")]
BindingIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="MCP binding ID")]

router = APIRouter(prefix="/api/mcp", tags=["MCP"])
service = McpService()


async def _writer(principal: CurrentPrincipalDep) -> CurrentPrincipalDep:
    """The caller of a write: refused when the credential carries a scope."""
    if carries_a_scope(principal):
        raise ScopedCredentialCannotWriteMcpError()

    return principal


WriterDep = Annotated[CurrentPrincipalDep, Depends(_writer)]


@router.post("/test", response_model=McpTestResponse, dependencies=[Depends(costly)])
async def test_mcp_server(body: McpTestRequest, principal: CurrentPrincipalDep) -> McpTestResponse:
    await public_endpoint(body.server.url)

    return await probe(body.server, body.timeout)


@router.get("/servers", response_model=list[McpServerRead], summary="List the MCP servers the caller can see")
async def list_servers(db: AsyncSessionDep, principal: CurrentPrincipalDep) -> list[McpServerRead]:
    return await service.list_visible(principal.user_id, db, settings.SECRET_KEY)


@router.post(
    "/servers",
    response_model=McpServerRead,
    status_code=status.HTTP_201_CREATED,
    summary="Define an MCP server and put it in force in one scope",
    responses={
        403: {"description": "Not allowed to write in that scope, or the credential carries a scope"},
        409: {"description": "That scope already holds a server of this name"},
        422: {"description": "The definition is not valid, or the scope is not available yet"},
    },
)
async def create_server(payload: McpServerCreate, db: AsyncSessionDep, principal: WriterDep) -> McpServerRead:
    return await service.create(payload, principal.user_id, principal.is_superuser, db, settings.SECRET_KEY)


@router.get(
    "/servers/{server_id}",
    response_model=McpServerRead,
    summary="Read an MCP server",
    responses={404: {"description": "No such server, or none the caller can see"}},
)
async def read_server(server_id: ServerIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> McpServerRead:
    return await service.get_visible(server_id, principal.user_id, db, settings.SECRET_KEY)


@router.patch(
    "/servers/{server_id}",
    response_model=McpServerRead,
    summary="Change an MCP server",
    responses={
        403: {"description": "Only the creator or an administrator may change it"},
        404: {"description": "No such server, or none the caller can see"},
        409: {"description": "That name is taken in a scope the server is in force in"},
    },
)
async def update_server(
    server_id: ServerIdDep, payload: McpServerUpdate, db: AsyncSessionDep, principal: WriterDep
) -> McpServerRead:
    return await service.change(server_id, payload, principal.user_id, principal.is_superuser, db, settings.SECRET_KEY)


@router.delete(
    "/servers/{server_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an MCP server and every binding of it",
    responses={
        403: {"description": "Only the creator or an administrator may delete it"},
        404: {"description": "No such server"},
    },
)
async def delete_server(server_id: ServerIdDep, db: AsyncSessionDep, principal: WriterDep) -> Response:
    await service.remove(server_id, principal.user_id, principal.is_superuser, db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/servers/{server_id}/bindings",
    response_model=McpServerRead,
    status_code=status.HTTP_201_CREATED,
    summary="Put an MCP server in force in one more scope",
    responses={409: {"description": "That scope already holds a server of this name"}},
)
async def bind_server(
    server_id: ServerIdDep, payload: McpBindingCreate, db: AsyncSessionDep, principal: WriterDep
) -> McpServerRead:
    return await service.bind(server_id, payload, principal.user_id, principal.is_superuser, db, settings.SECRET_KEY)


@router.patch(
    "/servers/bindings/{binding_id}",
    response_model=McpBindingRead,
    summary="Switch a binding on or off",
    responses={404: {"description": "No such binding, or none the caller can see"}},
)
async def update_binding(
    binding_id: BindingIdDep, payload: McpBindingUpdate, db: AsyncSessionDep, principal: WriterDep
) -> McpBindingRead:
    return await service.switch(binding_id, payload, principal.user_id, principal.is_superuser, db)


@router.delete(
    "/servers/bindings/{binding_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Take an MCP server out of one scope",
    responses={404: {"description": "No such binding, or none the caller can see"}},
)
async def delete_binding(binding_id: BindingIdDep, db: AsyncSessionDep, principal: WriterDep) -> Response:
    await service.unbind(binding_id, principal.user_id, principal.is_superuser, db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/servers/{server_id}/test",
    response_model=McpTestResponse,
    summary="Test the connection of a stored MCP server",
    dependencies=[Depends(costly)],
    responses={
        404: {"description": "No such server, or none the caller can see"},
        422: {"description": "The remote address or stored configuration is invalid"},
    },
)
async def test_stored_server(
    server_id: ServerIdDep,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    body: McpStoredTestRequest | None = None,
) -> McpTestResponse:
    """The stored header values are opened here and sent to the stored address only; none comes back."""
    server = await service._definition(server_id, principal.user_id, db)
    timeout = body.timeout if body else DEFAULT_TEST_TIMEOUT
    row = await auth.account_auth(db, principal.user_id, server.version_id) if server.version_id else None
    initial_grant = row.grant_revision if row else 0
    try:
        defaults = unseal_secrets(settings.SECRET_KEY, server.secrets_ciphertext) if server.secrets_ciphertext else {}
        secrets = auth.credentials(row, server.config, defaults, settings.SECRET_KEY)
    except InvalidToken as exc:
        raise McpSecretsUnreadableError() from exc
    if secrets is None:
        raise HTTPException(403, "Connect this account before running discovery.")
    start = time.monotonic()
    image = None
    if server.transport == "stdio":
        profile = await SandboxProfileService().choose(db, None, settings.SANDBOX_IMAGE)
        image = profile.image
        result = await discover(image, server.config, secrets.get("env", {}), timeout)
    else:
        target = McpTestServer(type=server.transport, url=server.config["url"], headers=secrets.get("headers", {}))
        await public_endpoint(target.url)
        result = await probe(target, timeout)
    if server.version_id:
        account = await auth.account_auth(db, principal.user_id, server.version_id, lock=True)
        await db.refresh(account)
        if account.grant_revision != initial_grant:
            raise HTTPException(409, "Authorization changed during discovery. Retry the check.")
        account.discovery = {
            "checked_at": datetime.now(UTC).isoformat(),
            "duration_ms": round((time.monotonic() - start) * 1000),
            "image": image,
            "ok": result.ok,
            "tools": result.tools if result.ok else [],
            "error_kind": None if result.ok else result.error_kind,
        }
        await db.commit()
    return result


@router.get("/servers/{server_id}/versions", response_model=list[McpVersionRead])
async def server_versions(server_id: ServerIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> list[McpVersionRead]:
    return await service.versions(server_id, principal.user_id, db)


async def _authorized_version(db: AsyncSession, server_id: int, version_id: int, user_id: int) -> McpVersion:
    await service._definition(server_id, user_id, db)
    version = await db.get(McpVersion, version_id)
    if version is None or version.server_id != server_id:
        raise HTTPException(404, "Version not found.")
    return version


VERSION_PATH = "/servers/{server_id}/versions/{version_id}"


@router.get(VERSION_PATH + "/authorization")
async def authorization(
    server_id: ServerIdDep, version_id: VersionIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> auth.AuthorizationStatus:
    await _authorized_version(db, server_id, version_id, principal.user_id)
    return auth.status(await auth.account_auth(db, principal.user_id, version_id))


@router.put(VERSION_PATH + "/credentials")
async def stage_credentials(
    server_id: ServerIdDep, version_id: VersionIdDep, body: auth.SecretStage, db: AsyncSessionDep, principal: WriterDep
) -> auth.AuthorizationStatus:
    version = await _authorized_version(db, server_id, version_id, principal.user_id)
    row = await auth.account_auth(db, principal.user_id, version_id, lock=True)
    auth.stage(row, version, body, settings.SECRET_KEY)
    await db.commit()
    return auth.status(row)


@router.post(VERSION_PATH + "/credentials/activate")
async def activate_credentials(
    server_id: ServerIdDep, version_id: VersionIdDep, db: AsyncSessionDep, principal: WriterDep
) -> auth.AuthorizationStatus:
    await _authorized_version(db, server_id, version_id, principal.user_id)
    row = await auth.account_auth(db, principal.user_id, version_id, lock=True)
    auth.activate(row)
    await db.commit()
    return auth.status(row)


@router.post(VERSION_PATH + "/oauth/start", dependencies=[Depends(a_redirect_a_link_can_carry)])
async def oauth_start(
    server_id: ServerIdDep, version_id: VersionIdDep, db: AsyncSessionDep, principal: WriterDep
) -> auth.AuthorizationStart:
    version = await _authorized_version(db, server_id, version_id, principal.user_id)
    row = await auth.account_auth(db, principal.user_id, version_id, lock=True)
    target = await auth.begin(row, version, settings.SECRET_KEY)
    await db.commit()
    return auth.AuthorizationStart(authorization_url=target)


@router.get(VERSION_PATH + "/oauth/callback", dependencies=[Depends(a_redirect_a_link_can_carry)])
async def oauth_callback(
    server_id: ServerIdDep,
    version_id: VersionIdDep,
    state: str,
    db: AsyncSessionDep,
    principal: WriterDep,
    code: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    version = await _authorized_version(db, server_id, version_id, principal.user_id)
    row = await auth.account_auth(db, principal.user_id, version_id, lock=True)
    await auth.exchange(db, row, version, state, None if error else code, settings.SECRET_KEY)
    return RedirectResponse("/mcp", status_code=303, headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


@router.delete(VERSION_PATH + "/authorization", status_code=204)
async def disconnect(server_id: ServerIdDep, version_id: VersionIdDep, db: AsyncSessionDep, principal: WriterDep) -> Response:
    version = await _authorized_version(db, server_id, version_id, principal.user_id)
    row = await auth.account_auth(db, principal.user_id, version_id, lock=True)
    await auth.revoke(db, row, version, settings.SECRET_KEY)
    return Response(status_code=204)
