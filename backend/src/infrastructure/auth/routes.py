"""The account routes this project mounts, and the OAuth router it mounts outside the API prefix.

``router`` carries crudauth's account router under ``/auth``, with ``set-password`` left out,
and its recovery router: email verification, password reset and the confirmed email change.
crudauth's session-management router comes with them: ``GET /sessions``,
``DELETE /sessions/{session_handle}``, ``POST /logout-all`` and ``POST /csrf/refresh``.
``root_routers`` carries crudauth's OAuth router when a provider is configured, and is empty
when none is.

The routes in ``SESSION_ONLY_PATHS`` are mounted behind ``get_session_principal``: changing a
password, moving an address and ending a session are things an account does while signed in,
not things another credential does on its behalf. The ones in ``PASSWORD_BUDGET_PATHS`` check a
password of their own, and are mounted behind the budget crudauth counts a password change
against, which is the account's rather than the caller's address.
"""

from typing import Annotated, Any, cast

from crudauth import Principal
from crudauth.account import build_account_router
from crudauth.email.router import build_email_router
from crudauth.exceptions import ForbiddenException, UnauthorizedException
from crudauth.ratelimit import KeyBy
from crudauth.transports.bearer.routes import TOKEN_VERSION_CLAIM, TokenType, verify_token
from crudauth.transports.session.management import build_session_management_router
from crudauth.utils import is_cross_site
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute

from ...modules.user.crud import crud_users
from ...wiring.transports import BEARER_TRANSPORT
from ..dependencies import AsyncSessionDep
from ..logging import get_logger
from .dependencies import get_optional_principal, get_session_principal
from .deps import a_redirect_a_link_can_carry, body_a_database_can_hold, credentials_a_database_can_hold
from .setup import auth as crud_auth
from .setup import session_transport

logger = get_logger()

router = APIRouter(tags=["Authentication"])

SESSION_ONLY_PATHS = ("/change-password", "/email/change-request")
"""The crudauth routes this project reserves for a signed-in session."""

PASSWORD_BUDGET_PATHS = ("/email/change-request",)
"""The crudauth routes whose own password check counts against the account's budget."""

PASSWORD_ATTEMPT_ACTION = "change_password"
"""The action that budget is counted under, the one crudauth's password change uses."""

_password_budget = crud_auth.rate_limit(PASSWORD_ATTEMPT_ACTION, key=KeyBy.USER)


def _mount(source: APIRouter) -> None:
    """Mount ``source``'s routes under ``router``, each with the gates its path calls for."""
    open_router, session_only, counted = APIRouter(), APIRouter(), APIRouter()
    for route in source.routes:
        api_route = cast(APIRoute, route)
        api_route.tags = []
        if api_route.path in PASSWORD_BUDGET_PATHS:
            counted.routes.append(api_route)
        else:
            target = session_only if api_route.path in SESSION_ONLY_PATHS else open_router
            target.routes.append(api_route)

    guards = [Depends(body_a_database_can_hold), Depends(a_redirect_a_link_can_carry)]
    session = Depends(get_session_principal)
    router.include_router(open_router, dependencies=guards)
    router.include_router(session_only, dependencies=[*guards, session])
    router.include_router(counted, dependencies=[*guards, session, Depends(_password_budget)])


_account_router = build_account_router(crud_auth, crud_auth.sessions)
_account_router.routes = [
    route
    for route in _account_router.routes
    if isinstance(route, APIRoute) and route.path not in {"/set-password", "/token", "/refresh"}
]
_mount(_account_router)

_mount(build_session_management_router(crud_auth, crud_auth.sessions))

if crud_auth.emails is not None:
    _mount(build_email_router(auth=crud_auth, service=crud_auth.emails))


def _with_the_redirect_guard(source: APIRouter) -> APIRouter:
    """``source``'s routes, each behind the guard on where a flow may send the browser."""
    guarded = APIRouter()
    guarded.include_router(source, dependencies=[Depends(a_redirect_a_link_can_carry)])

    return guarded


root_routers: tuple[APIRouter, ...] = (_with_the_redirect_guard(crud_auth.oauth_router),) if crud_auth.oauth is not None else ()


@router.post(
    "/login",
    dependencies=[Depends(credentials_a_database_can_hold)],
    summary="User Login",
    description="""
            Authenticates a user and creates a new session.

            This endpoint accepts username/email and password credentials and verifies them.
            On successful authentication:
            - A new session is created
            - A session ID is set as an HTTP-only cookie
            - A CSRF token is generated for protection against CSRF attacks

            With remember_me=true the session cookie persists across browser
            restarts; otherwise it ends with the browser session.

            The endpoint is protected by rate limiting to prevent brute force attacks.
            After multiple failed attempts, further login attempts will be temporarily blocked.
            A request the browser marks as sent from another site is refused, so a
            third-party page can't sign a visitor into an account it controls.
            """,
    responses={
        200: {"description": "Login successful, session created"},
        401: {"description": "Authentication failed"},
        403: {"description": "Cross-site login request"},
        429: {"description": "Too many login attempts, try again later"},
    },
    response_description="The signed-in user's id and username, and the CSRF token for subsequent requests",
)
async def login(request: Request, response: Response, db: AsyncSessionDep) -> dict[str, Any]:
    """Login endpoint to get session cookies.

    Credentials go through crudauth's ``authenticate_password`` (timing-equalized
    check, disabled-account guard, escalating lockout that answers 429 +
    Retry-After), and the session is completed by the session transport, which
    sets the cookies and fires the ``on_after_login`` hook.
    """
    if is_cross_site(request):
        raise ForbiddenException("Cross-site login requests are not allowed.")

    content_type = request.headers.get("content-type", "")
    if content_type.startswith("application/json"):
        payload = await request.json()
        username = payload.get("username") or payload.get("email") if isinstance(payload, dict) else None
        password = payload.get("password") if isinstance(payload, dict) else None
        remember_me = bool(payload.get("remember_me", False)) if isinstance(payload, dict) else False
    else:
        form = await request.form()
        username = form.get("username") or form.get("email")
        password = form.get("password")
        remember_me = str(form.get("remember_me", "false")).lower() in {"1", "true", "on", "yes"}

    if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
        raise HTTPException(status_code=422, detail="username and password are required")
    if "\x00" in username or "\x00" in password:
        raise HTTPException(status_code=422, detail="Credentials cannot contain NUL characters")

    user = await crud_auth.authenticate_password(db, username, password, request=request)
    session_body = await session_transport.complete_login(
        request,
        response,
        user,
        {
            "remember_me": remember_me,
            "metadata": {"login_type": "password", "username": crud_auth.repo.get(user, "username")},
        },
    )
    bearer_body = BEARER_TRANSPORT.issue_tokens(user, response=response)
    user_dict = crud_auth.repo.to_dict(user)
    return {
        **session_body,
        "token": bearer_body["access_token"],
        "user": _public_user(user_dict),
    }


def _public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(user.get("id")),
        "username": user.get("username", ""),
        "email": user.get("email", ""),
        "name": user.get("name") or user.get("username", ""),
        "avatar": user.get("profile_image_url") or "",
        "role": "ADMIN" if user.get("is_superuser") else "USER",
        "provider": "local",
        "type": "managed",
    }


@router.post("/refresh")
async def refresh(request: Request, db: AsyncSessionDep) -> dict[str, Any]:
    token = await BEARER_TRANSPORT.read_refresh(request)
    if not token:
        raise UnauthorizedException("Refresh token missing")
    runtime = BEARER_TRANSPORT.runtime
    payload = verify_token(token, runtime.secret_key, TokenType.REFRESH, algorithm=runtime.algorithm)
    if payload is None:
        raise UnauthorizedException("Invalid or expired refresh token")
    user = await runtime.repo.get_by_id(db, payload["sub"])
    if user is None or not runtime.repo.is_active(user):
        raise UnauthorizedException("Invalid or expired refresh token")
    if payload.get(TOKEN_VERSION_CLAIM, 0) != runtime.repo.token_version(user):
        raise UnauthorizedException("Invalid or expired refresh token")
    scopes = BEARER_TRANSPORT.clamp_scopes(payload.get("scopes") or ())
    access_token = BEARER_TRANSPORT.access_token(user, scopes)
    return {"token": access_token, "user": _public_user(runtime.repo.to_dict(user))}


@router.post(
    "/logout",
    summary="User Logout",
    description="""
            Terminates the current user session.

            This endpoint:
            - Invalidates the active session in the storage backend
            - Clears the cookies of every configured transport

            After logout, the user will need to authenticate again to access
            protected resources. Any existing session tokens will no longer be valid.
            """,
    responses={200: {"description": "Logout successful, session terminated"}, 401: {"description": "Not authenticated"}},
    response_description="Confirmation of successful logout",
)
async def logout(
    request: Request,
    response: Response,
    db: AsyncSessionDep,
    _: Annotated[Principal, Depends(get_session_principal)],
) -> dict[str, str]:
    """End the session the cookie names, clear the cookies and run the logout hook.

    The session transport does all of it (CSRF-protected); the dependency is what
    reserves the route for a session.
    """
    await session_transport.complete_logout(request, response, db)

    return {"message": "Logged out successfully"}


@router.get("/check-auth")
async def check_auth(
    principal: Annotated[Principal | None, Depends(get_optional_principal)],
    db: AsyncSessionDep,
) -> dict[str, Any]:
    """
    Check if the user is authenticated and return basic user information.

    This is useful for clients to verify authentication status. It responds to both
    authenticated and anonymous callers (anonymous gets ``authenticated: false``
    rather than a 401).

    Returns:
        Authentication status and user information if authenticated.
    """
    if principal is None:
        return {"authenticated": False, "message": "Not authenticated"}

    try:
        user = await crud_users.get(db=db, id=principal.user_id, is_deleted=False)

        if not user:
            return {"authenticated": False, "message": "User not found"}

        session_id = principal.metadata.get("session_id")
        session = await crud_auth.sessions.validate_session(session_id) if session_id else None

        return {
            "authenticated": True,
            "user": {
                "id": user["id"],
                "username": user["username"],
                "email": user["email"],
                "oauth_provider": user.get("oauth_provider"),
            },
            "session": {
                "created_at": session.created_at.isoformat() if session and session.created_at else None,
                "last_activity": session.last_activity.isoformat() if session and session.last_activity else None,
            },
        }
    except Exception as e:
        logger.error(f"Error checking authentication: {str(e)}", exc_info=True)
        return {"authenticated": False, "message": "Error checking authentication status"}
