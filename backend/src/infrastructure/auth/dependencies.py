"""Auth dependencies: resolve the crudauth ``Principal``, the dict-compat user, and permissions.

Routes depend on these; they wrap the crudauth ``auth`` singleton so the session
engine (validation, CSRF, lockout) lives in crudauth while handlers keep their
existing dict/Principal contracts. ``get_current_user`` returns the same user
dict the rest of the app (and the API-key module) already consumes, so the public
contract is unchanged.
"""

from typing import Annotated, Any, cast

from crudauth import Principal
from crudauth.exceptions import ForbiddenException, UnauthorizedException
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ...modules.user.crud import crud_users
from ..config.settings import settings
from ..database.session import async_session
from .scope import carries_a_scope
from .setup import auth

_session_principal = auth.current_user(transport="session")
_bearer_principal = auth.current_user(transport="bearer")
_api_key_principal = auth.current_user(transport="apikey")
_session_optional_principal = auth.current_user(optional=True, transport="session")
_bearer_optional_principal = auth.current_user(optional=True, transport="bearer")


async def get_current_principal(
    request: Request,
    db: Annotated[AsyncSession, Depends(async_session)],
) -> Principal:
    """Resolve bearer requests before the session cookie.

    The web client receives both a session cookie and a JWT at login.  A request that
    carries the JWT must use the bearer transport, otherwise crudauth correctly applies
    the session transport's CSRF check even though the client is using the token.
    Requests without a bearer token keep the session transport and its CSRF protection.
    """
    if request.headers.get("authorization"):
        resolver = _bearer_principal
    elif request.headers.get("x-api-key"):
        resolver = _api_key_principal
    else:
        resolver = _session_principal
    principal = await resolver(request, db)
    return cast(Principal, principal)


async def get_session_principal(
    principal: Annotated[Principal, Depends(auth.current_user(transport="session"))],
) -> Principal:
    """The principal of a route only a signed-in session may reach.

    Only the session transport is tried, so a request authenticated by another
    credential — an API key — answers 401 here however valid that credential is.
    """
    return principal


async def get_freshly_signed_in_principal(
    principal: Annotated[Principal, Depends(get_session_principal)],
) -> Principal:
    """The principal of a route that asks an account to prove it is still at the keyboard.

    Answers 403 unless the session signed in within ``FRESH_SIGN_IN_SECONDS``, and asks
    nothing while that setting is unset.
    """
    if settings.FRESH_SIGN_IN_SECONDS is None:
        return principal

    if not await auth.signed_in_recently(principal):
        raise ForbiddenException("Sign in again to continue.")

    return principal


async def get_optional_principal(
    request: Request,
    db: Annotated[AsyncSession, Depends(async_session)],
) -> Principal | None:
    """The crudauth ``Principal`` if authenticated, else ``None`` (never raises on absence).

    Still enforces CSRF on unsafe methods when a session is present.
    """
    if request.headers.get("authorization"):
        resolver = _bearer_optional_principal
    elif request.headers.get("x-api-key"):
        # A presented API key is a credential attempt, even on endpoints that
        # also allow anonymous callers.  Use the strict transport so invalid
        # keys and per-key rate-limit refusals cannot be swallowed as anonymous.
        resolver = _api_key_principal
    else:
        resolver = _session_optional_principal
    return cast(Principal | None, await resolver(request, db))


async def get_current_user(
    principal: Annotated[Principal | None, Depends(get_optional_principal)],
    db: Annotated[AsyncSession, Depends(async_session)],
) -> dict[str, Any]:
    """Get the current authenticated user as a dict (resolved by crudauth).

    crudauth validates the cookie and enforces CSRF on unsafe methods; we re-load
    the full row (filtering soft-deleted users) so the return value stays the dict
    the handlers expect.

    Raises:
        UnauthorizedException: If not authenticated or the user doesn't exist.
    """
    credentials_exception = UnauthorizedException("Not authenticated")

    if principal is None:
        raise credentials_exception

    user = await crud_users.get(db=db, id=principal.user_id, is_deleted=False)

    if user is None:
        raise credentials_exception

    return user


async def get_optional_user(
    principal: Annotated[Principal | None, Depends(get_optional_principal)],
    db: Annotated[AsyncSession, Depends(async_session)],
) -> dict[str, Any] | None:
    """Get the current user as a dict if authenticated, None otherwise."""
    if principal is None:
        return None

    return await crud_users.get(db=db, id=principal.user_id, is_deleted=False)


async def get_current_superuser(
    principal: Annotated[Principal, Depends(get_current_principal)],
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> dict[str, Any]:
    """Get the current user as a dict, requiring superuser privileges (403 otherwise).

    A credential that carries a scope is refused however its account is marked: the flag
    grants what no scope can name.
    """
    if carries_a_scope(principal) or not principal.is_superuser:
        raise ForbiddenException("Insufficient privileges")

    return current_user
