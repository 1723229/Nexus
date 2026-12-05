"""One budget for the requests that cost something outside the API: a sandbox, an outbound call, an image build.

The API throttle of the account routes counts each route on its own and sizes it by tier. These routes share a
single budget per account instead, so spending it on one never buys more of another. The root routes (the
conversation, gateway and registry ones) are not throttled by that mechanism, and the gateway carries the
chat's own traffic, which a per-route default would cut off. Only what is expensive is limited here.
"""

from crudauth import Principal
from crudauth.ratelimit import RateLimit
from crudauth.utils import client_ip_key, get_client_ip
from fastapi import Request

from ...infrastructure.auth.setup import auth
from ...infrastructure.config.settings import settings

COSTLY_ACTION = "costly"


async def costly_limit(request: Request, principal: Principal | None) -> RateLimit | None:
    """The shared budget, or ``None`` when ``COSTLY_RATE_LIMIT_LIMIT`` is 0 and nothing is limited."""
    if settings.COSTLY_RATE_LIMIT_LIMIT <= 0:
        return None

    return RateLimit(settings.COSTLY_RATE_LIMIT_LIMIT, settings.COSTLY_RATE_LIMIT_PERIOD)


def costly_key(request: Request, principal: Principal | None) -> str:
    """Whose budget a request counts against: the account's, else the address's."""
    if principal is not None:
        return f"user:{principal.user_id}"

    return f"ip:{client_ip_key(get_client_ip(request, settings.TRUSTED_PROXY_HOPS))}"


costly = auth.rate_limit(COSTLY_ACTION, costly_limit, key=costly_key)
"""A dependency for the routes that start a sandbox, call out, or build an image."""
