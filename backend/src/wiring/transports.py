"""The authentication transports this project registers beside the session one."""

from crudauth import BearerTransport, CookieConfig, Transport

from ..infrastructure.config.settings import settings
from ..modules.api_keys.transport import APIKeyTransport

BEARER_TRANSPORT = BearerTransport(cookies=CookieConfig(secure=settings.SESSION_SECURE_COOKIES))

EXTRA_TRANSPORTS: tuple[Transport, ...] = (BEARER_TRANSPORT, APIKeyTransport())
