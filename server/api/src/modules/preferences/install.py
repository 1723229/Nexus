"""What the preferences feature adds to the app: the engine's error answers, and a context per account."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from nexus.agent_server.api import add_domain_error_handler
from nexus.agent_server.persistence import SettingsFileUnreadableError
from nexus.agent_server.server_context import ServerContext, get_server_context

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.config.settings import settings
from .contexts import ContextCache

_cache: ContextCache | None = None


def _contexts() -> ContextCache:
    global _cache
    if _cache is None:
        _cache = ContextCache(settings.SECRET_KEY, settings.SANDBOX_DATA_DIR)

    return _cache


async def context_of_caller(principal: CurrentPrincipalDep) -> ServerContext:
    """The engine context of whoever is signed in, which is what the engine's routers are given."""
    return _contexts().get(principal.user_id)


async def _settings_file_unreadable(_request: Request, _error: Exception) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": "Settings file is corrupted or encrypted with a different key"})


def install(app: FastAPI) -> None:
    """Answer the engine's errors as the engine does, and hand its routers the caller's own context."""
    add_domain_error_handler(app)
    app.add_exception_handler(SettingsFileUnreadableError, _settings_file_unreadable)
    app.dependency_overrides[get_server_context] = context_of_caller
