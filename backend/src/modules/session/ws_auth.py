"""Who a websocket belongs to, decided from the token of its first frame.

The token is the same Bearer access token a REST call carries.  It is put into a synthetic http request, because
crudauth reads its credentials from a request and nothing else, and handed to ``auth.resolve_principal``.  That tries the
transports in their configured order and checks the signature, the expiry, the token version and whether the account is
active exactly as REST does, so none of it is written twice here.  It does not check CSRF, which a token in a frame is
not exposed to: the browser never sends one on its own.

A token is looked at once, at the handshake.  The access token lives 15 minutes, so a socket that outlives it is kept
honest by ``still_active``, which the connection asks again every few minutes.
"""

from __future__ import annotations

from crudauth import Principal
from sqlalchemy import select
from starlette.requests import Request

from ...infrastructure.auth.setup import auth
from ...infrastructure.database.session import get_session_factory
from ..user.models import User

MAX_TOKEN_CHARS = 8192


def _request_with(token: str) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": [(b"authorization", b"Bearer " + token.encode("latin-1"))],
        "client": None,
        "server": ("websocket", 0),
        "scheme": "http",
        "http_version": "1.1",
    }
    return Request(scope)


async def principal_for_token(token: str) -> Principal | None:
    """The principal the token names, or None for a token that is empty, malformed, expired or revoked."""
    if not token or len(token) > MAX_TOKEN_CHARS:
        return None
    try:
        request = _request_with(token)
    except UnicodeEncodeError:
        return None  # a header carries latin-1; a token is ASCII
    return await auth.resolve_principal(request)


async def still_active(user_id: int) -> bool:
    """Whether the account still exists and is not deactivated, for the periodic check of an open socket."""
    async with get_session_factory()() as db:
        row = await db.execute(select(User.is_deleted).where(User.id == user_id))
        found = row.first()
    return found is not None and not found[0]
