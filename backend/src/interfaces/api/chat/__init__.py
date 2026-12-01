"""First-party chat HTTP contract used by the web client."""

from fastapi import APIRouter

from .bootstrap import router as bootstrap_router
from .conversations import router as conversations_router
from .messages import router as messages_router
from .projects import router as projects_router
from .session_ws import router as session_ws_router

router = APIRouter(tags=["Chat"])
router.include_router(bootstrap_router)
router.include_router(projects_router)
router.include_router(conversations_router)
router.include_router(messages_router)
router.include_router(session_ws_router)
