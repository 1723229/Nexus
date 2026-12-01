"""The composition root: what the app mounts, starts and installs.

Written by the generator in `tools/removal_drill.py`, which a test compares this file against:
imports and literals only, so ruff, mypy and an IDE see exactly what is wired.
"""

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, FastAPI

from ..infrastructure.acp.routes import router as acp_router
from ..infrastructure.auth.dependencies import get_current_superuser
from ..infrastructure.auth.install import install as accounts_install
from ..infrastructure.auth.routes import root_routers as accounts_root_routers
from ..infrastructure.auth.routes import router as auth_router
from ..infrastructure.auth.setup import lifecycle as accounts_lifecycle
from ..infrastructure.cache.initialize import lifecycle as cache_lifecycle
from ..infrastructure.composition import Lifecycle, RouterMount
from ..infrastructure.ratelimit.dependency import api_rate_limit_dependency
from ..infrastructure.taskiq.lifecycle import lifecycle as taskiq_lifecycle
from ..interfaces.admin.initialize import install as admin_install
from ..modules.agent.routes import credentials_router
from ..modules.agent.routes import router as agents_router
from ..modules.api_keys.install import install as api_keys_install
from ..modules.api_keys.routes import router as api_keys_router
from ..modules.conversation.routes import router as conversations_router
from ..modules.file.routes import router as files_router
from ..modules.market.routes import router as market_router
from ..modules.mcp.routes import router as mcp_router
from ..modules.notification.routes import router as notifications_router
from ..modules.project.routes import router as projects_router
from ..modules.rate_limit.routes import router as rate_limits_router
from ..modules.rate_limit.routes import user_rate_limits_router
from ..modules.role.routes import permissions_router, user_roles_router
from ..modules.role.routes import router as roles_router
from ..modules.schedule.routes import router as schedules_router
from ..modules.session.bus import lifecycle as session_bus_lifecycle
from ..modules.session.dispatch import lifecycle as session_lifecycle
from ..modules.session.routes import router as session_router
from ..modules.skill.routes import router as skills_router
from ..modules.team.routes import router as teams_router
from ..modules.tier.routes import router as tiers_router
from ..modules.tier.routes import user_tier_router
from ..modules.user.routes import router as users_router
from ..modules.voice.routes import router as voice_router

ROUTER_MOUNTS: tuple[RouterMount, ...] = (
    RouterMount(users_router, "/users", throttled=True),
    RouterMount(user_tier_router, "/users", throttled=True),
    RouterMount(user_rate_limits_router, "/users", throttled=True),
    RouterMount(user_roles_router, "/users", throttled=True),
    RouterMount(teams_router, "/teams", throttled=True),
    RouterMount(agents_router, "/agents", throttled=True),
    RouterMount(credentials_router, "/provider-credentials", throttled=True),
    RouterMount(projects_router, "/projects", throttled=True),
    RouterMount(conversations_router, "/conversations", throttled=True),
    RouterMount(session_router, "/conversations", throttled=True),
    RouterMount(files_router, "/files", throttled=True),
    RouterMount(mcp_router, "/mcp", throttled=True),
    RouterMount(market_router, "/market", throttled=True),
    RouterMount(skills_router, "/skills", throttled=True),
    RouterMount(schedules_router, "/schedules", throttled=True),
    RouterMount(notifications_router, "/notifications", throttled=True),
    RouterMount(voice_router, "/files/speech", throttled=True),
    RouterMount(acp_router, "/acp", throttled=True),
    RouterMount(tiers_router, "/tiers", throttled=True),
    RouterMount(rate_limits_router, "/rate-limits", throttled=True),
    RouterMount(auth_router, "/auth", throttled=False),
    RouterMount(api_keys_router, "/api-keys", throttled=True),
    RouterMount(permissions_router, "/permissions", throttled=True),
    RouterMount(roles_router, "/roles", throttled=True),
    RouterMount(roles_router, "/admin/roles", throttled=True),
)
ROOT_ROUTERS: tuple[APIRouter, ...] = accounts_root_routers
API_THROTTLE: tuple[Any, ...] = (Depends(api_rate_limit_dependency),)
LIFECYCLES: tuple[Lifecycle, ...] = (
    accounts_lifecycle,
    cache_lifecycle,
    taskiq_lifecycle,
    session_bus_lifecycle,
    session_lifecycle,
)
INSTALLERS: tuple[Callable[[FastAPI], None], ...] = (
    accounts_install,
    api_keys_install,
    admin_install,
)
DOCS_GUARD: Callable[..., Any] | None = get_current_superuser
