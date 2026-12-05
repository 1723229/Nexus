"""Conversation-addressed APIs with workspace and terminal-history context.

Local processes still share the host; these path
checks are routing safeguards, not a sandbox for arbitrary shell commands.
"""

import asyncio
import fnmatch
import os
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute

from nexus.agent_server.bash_router import bash_router
from nexus.agent_server.conversation_registry import ConversationRegistry
from nexus.agent_server.conversation_service import ConversationService
from nexus.agent_server.dependencies import (
    get_conversation_registry,
    get_conversation_service,
    get_event_service,
)
from nexus.agent_server.file_router import file_router
from nexus.agent_server.git_router import runtime_git_router
from nexus.sdk.errors import NotFound, Unprocessable


async def bind_local_conversation_runtime(
    runtime_conversation_id: UUID,
    request: Request,
    conversation_service: ConversationService = Depends(get_conversation_service),
    registry: ConversationRegistry = Depends(get_conversation_registry),
) -> None:
    event_service = await get_event_service(
        runtime_conversation_id, conversation_service, registry
    )
    if event_service is None:
        raise NotFound("Conversation not found")
    request.state.runtime_event_service = event_service
    workspace_dir = event_service.get_conversation().workspace.working_dir
    for name in ("path", "workspace_dir"):
        requested_path = request.path_params.get(name) or request.query_params.get(name)
        if requested_path is not None and not await asyncio.to_thread(
            _is_inside, Path(requested_path), Path(workspace_dir)
        ):
            raise Unprocessable(f"{name} must be inside the conversation workspace")
    trajectory_id = request.path_params.get("conversation_id")
    if trajectory_id is not None:
        try:
            matches = UUID(trajectory_id) == runtime_conversation_id
        except ValueError as exc:
            raise Unprocessable("Invalid trajectory conversation id") from exc
        if not matches:
            raise Unprocessable("Trajectory must belong to the selected conversation")


def _is_inside(path: Path, workspace_dir: Path) -> bool:
    """Whether absolute ``path`` resolves inside ``workspace_dir``."""
    return path.is_absolute() and path.resolve().is_relative_to(workspace_dir.resolve())


class RuntimeRouter(APIRouter):
    def add_api_route(
        self, path: str, endpoint: Callable[..., Any], **kwargs: Any
    ) -> None:
        kwargs["route_class_override"] = self.route_class
        if kwargs.get("response_class") is FileResponse:
            responses = deepcopy(kwargs.get("responses", {}))
            responses.get(200, {}).get("content", {}).pop("application/json", None)
            kwargs["responses"] = responses
        super().add_api_route(path, endpoint, **kwargs)


def _workspace_files(
    root: Path, exclude: list[str], limit: int, include_symlinks: bool
) -> dict:
    paths: list[str] = []
    root = root.resolve(strict=True)
    for directory, dirs, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        relative = parent.relative_to(root)
        dirs[:] = sorted(
            name
            for name in dirs
            if name != ".git"
            and not any(
                fnmatch.fnmatchcase(
                    (relative / name).as_posix() if "/" in pattern else name,
                    pattern.removeprefix("./"),
                )
                for pattern in exclude
            )
        )
        for name in sorted(files):
            path = parent / name
            if path.is_symlink() and not include_symlinks:
                continue
            try:
                resolved = path.resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if (
                not resolved.is_relative_to(root)
                or ".git" in resolved.relative_to(root).parts
                or not resolved.is_file()
            ):
                continue
            if limit and len(paths) == limit:
                return {"paths": sorted(paths), "isTruncated": True}
            paths.append((relative / name).as_posix())
    return {"paths": sorted(paths), "isTruncated": False}


async def list_runtime_files(
    request: Request,
    exclude: list[str] = Query(default=[]),
    limit: int = Query(default=2000, ge=0),
    include_symlinks: bool = False,
) -> dict:
    workspace = request.state.runtime_event_service.get_conversation().workspace
    return await asyncio.to_thread(
        _workspace_files, Path(workspace.working_dir), exclude, limit, include_symlinks
    )


def create_runtime_router(route_class: type[APIRoute] = APIRoute) -> APIRouter:
    router = RuntimeRouter(
        prefix="/conversations/{runtime_conversation_id}",
        route_class=route_class,
        dependencies=[Depends(bind_local_conversation_runtime)],
    )
    router.add_api_route(
        "/file/list", list_runtime_files, methods=["GET"], tags=["Files"]
    )
    for source in (
        bash_router,
        file_router,
        runtime_git_router,
    ):
        router.include_router(source)
    return router
