"""Application HTTP API assembly."""

from fastapi import APIRouter

from ...infrastructure.config.settings import settings
from ...wiring.app import API_THROTTLE, ROUTER_MOUNTS
from .chat import router as chat_router
from .credentials import router as credentials_router
from .extras import router as extras_router

router = APIRouter()
api_router = APIRouter()
api_router.include_router(extras_router)
api_router.include_router(chat_router)
api_router.include_router(credentials_router, dependencies=list(API_THROTTLE))
for mount in ROUTER_MOUNTS:
    api_router.include_router(mount.router, prefix=mount.prefix, dependencies=list(API_THROTTLE) if mount.throttled else [])
router.include_router(api_router, prefix=settings.API_PREFIX)
