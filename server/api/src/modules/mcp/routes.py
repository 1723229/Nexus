"""The MCP servers an account defines and puts in force, and the connection test.

A response never carries a secret value: it names the env and header entries, each shown as a mask. A
credential that carries a scope may read but not write, because a server definition is a command or an
address the agent will run or call.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response, status

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.config.settings import settings
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import MAX_INTEGER_ID
from ..gateway.throttle import costly
from .exceptions import McpProjectScopeDeferredError, ScopedCredentialCannotWriteMcpError
from .probe import probe
from .schemas import DEFAULT_TEST_TIMEOUT, McpTestRequest, McpTestResponse
from .server_schemas import (
    McpBindingCreate,
    McpBindingRead,
    McpBindingUpdate,
    McpServerCreate,
    McpServerRead,
    McpServerUpdate,
    McpStoredTestRequest,
)
from .service import McpService
from .urls import public_endpoint

ServerIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="MCP server ID")]
BindingIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="MCP binding ID")]

router = APIRouter(prefix="/api/mcp", tags=["MCP"])
service = McpService()


async def _writer(principal: CurrentPrincipalDep) -> CurrentPrincipalDep:
    """The caller of a write: refused when the credential carries a scope."""
    if carries_a_scope(principal):
        raise ScopedCredentialCannotWriteMcpError()

    return principal


WriterDep = Annotated[CurrentPrincipalDep, Depends(_writer)]


def _no_project_scope(scope: str) -> None:
    if scope == "project":
        raise McpProjectScopeDeferredError()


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
    _no_project_scope(payload.scope)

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
    _no_project_scope(payload.scope)

    return await service.bind(server_id, payload, principal.user_id, principal.is_superuser, db, settings.SECRET_KEY)


@router.patch(
    "/bindings/{binding_id}",
    response_model=McpBindingRead,
    summary="Switch a binding on or off",
    responses={404: {"description": "No such binding, or none the caller can see"}},
)
async def update_binding(
    binding_id: BindingIdDep, payload: McpBindingUpdate, db: AsyncSessionDep, principal: WriterDep
) -> McpBindingRead:
    return await service.switch(binding_id, payload, principal.user_id, principal.is_superuser, db)


@router.delete(
    "/bindings/{binding_id}",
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
        422: {"description": "A command server cannot be tested here, or the address is not a public one"},
    },
)
async def test_stored_server(
    server_id: ServerIdDep,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    body: McpStoredTestRequest | None = None,
) -> McpTestResponse:
    """The stored header values are opened here and sent to the stored address only; none comes back."""
    target = await service.test_target(server_id, principal.user_id, db, settings.SECRET_KEY)
    await public_endpoint(target.url)

    return await probe(target, body.timeout if body is not None else DEFAULT_TEST_TIMEOUT)
