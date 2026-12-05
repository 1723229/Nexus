"""Static webserver for a conversation's workspace.

Exposes the contents of a conversation's workspace directory at
``/conversations/{conversation_id}/workspace/{file_path:path}``.  When the
``api_router`` mounts this router under the ``/api`` prefix, the public URL
becomes ``/api/conversations/{conversation_id}/workspace/...``.

Behaves like a plain static file server:
- A request for a file returns that file with an inferred ``Content-Type``.
- A request that resolves to a directory serves ``index.html`` if present,
  otherwise returns 404.
- Path traversal outside of the workspace is rejected.
"""

import asyncio
import mimetypes
import os
import stat
import sys
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from starlette.types import Receive, Scope, Send

from nexus.agent_server.conversation_service import ConversationService
from nexus.agent_server.dependencies import get_conversation_service
from nexus.agent_server.errors import error_responses
from nexus.sdk.errors import Invalid, NotFound
from nexus.sdk.logger import get_logger
from nexus.sdk.workspace import LocalWorkspace

logger = get_logger(__name__)

workspace_router = APIRouter(prefix="/conversations", tags=["Workspace"])


def conversation_workspace_url_path(conversation_id: UUID | str) -> str:
    """Return the relative URL prefix that serves a conversation's workspace.

    The returned path always ends with a trailing slash so callers can
    join it directly with relative file paths.
    """
    return f"/api/conversations/{conversation_id}/workspace/"


async def _resolve_workspace_dir(
    conversation_id: UUID,
    conversation_service: ConversationService,
) -> Path:
    event_service = await conversation_service.get_event_service(conversation_id)
    if event_service is None:
        raise NotFound(f"Conversation not found: {conversation_id}")
    workspace = event_service.stored.workspace
    if not isinstance(workspace, LocalWorkspace):
        raise NotFound("Conversation workspace is not local; cannot be served")
    workspace_dir = await asyncio.to_thread(Path(workspace.working_dir).resolve)
    if not await asyncio.to_thread(workspace_dir.is_dir):
        raise NotFound("Workspace directory does not exist")
    return workspace_dir


def _resolve_target(workspace_dir: Path, file_path: str) -> Path:
    """Resolve ``file_path`` under ``workspace_dir`` safely.

    Rejects any path that escapes ``workspace_dir`` after resolution.
    """
    candidate = (workspace_dir / file_path).resolve()
    if candidate != workspace_dir and not candidate.is_relative_to(workspace_dir):
        raise Invalid("Path is outside the workspace")
    if ".git" in candidate.relative_to(workspace_dir).parts:
        raise NotFound("File not found")
    return candidate


class _OpenedFileResponse(FileResponse):
    """Keep the validated Linux file descriptor open through range/stream reads."""

    fd: int

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            # A server-side pathsend could open the proc path after this
            # response has released the descriptor. Stream it before closing.
            extensions = dict(scope.get("extensions", {}))
            extensions.pop("http.response.pathsend", None)
            await super().__call__({**scope, "extensions": extensions}, receive, send)
        finally:
            os.close(self.fd)


def _serve_path(workspace_dir: Path, file_path: str) -> FileResponse:
    target = _resolve_target(workspace_dir, file_path)
    if target.is_dir():
        target = _resolve_target(
            workspace_dir, str(target.relative_to(workspace_dir) / "index.html")
        )
    if not target.is_file():
        raise NotFound("File not found")
    if sys.platform != "linux":
        return FileResponse(path=target)

    # The agent can rename files or replace path components while we serve the
    # workspace. Authorize the open object and stream that same object.
    try:
        fd = os.open(target, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as exc:
        raise NotFound("File not found") from exc
    try:
        opened_path = Path(f"/proc/self/fd/{fd}")
        opened = opened_path.resolve(strict=True)
        if (
            not opened.is_relative_to(workspace_dir)
            or ".git" in opened.relative_to(workspace_dir).parts
        ):
            raise Invalid("Path is outside the workspace")
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise NotFound("File not found")
        response = _OpenedFileResponse(
            opened_path,
            media_type=mimetypes.guess_type(target.name)[0]
            or "application/octet-stream",
            stat_result=info,
        )
        response.fd = fd
        return response
    except BaseException:
        os.close(fd)
        raise


@workspace_router.get(
    "/{conversation_id}/workspace",
    responses=error_responses({NotFound: "File or conversation not found"}),
)
async def serve_workspace_root(
    conversation_id: UUID,
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> FileResponse:
    """Serve ``index.html`` from the conversation's workspace root."""
    workspace_dir = await _resolve_workspace_dir(conversation_id, conversation_service)
    return await asyncio.to_thread(_serve_path, workspace_dir, "")


@workspace_router.get(
    "/{conversation_id}/workspace/{file_path:path}",
    responses=error_responses({NotFound: "File or conversation not found"}),
)
async def serve_workspace_file(
    conversation_id: UUID,
    file_path: str,
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> FileResponse:
    """Serve a file (or directory ``index.html``) from the workspace."""
    workspace_dir = await _resolve_workspace_dir(conversation_id, conversation_service)
    return await asyncio.to_thread(_serve_path, workspace_dir, file_path)
