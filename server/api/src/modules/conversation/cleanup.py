"""Removing the directories of conversations and projects that were deleted long enough ago.

Deleting a conversation or a project only hides it, so what it left on the data volume stays for a
retention period. The sweep walks the directories on the volume rather than the deleted rows, so a
directory that is already gone costs nothing the next day. It removes one only when its row says it was
deleted before the cutoff and no container of it can still be mounting it. A name from the listing must
have the shape of an id before it is looked up, and a path is only removed when it is a real directory
inside the root it was listed from.
"""

import asyncio
import logging
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..project.models import Project
from ..sandbox.models import ACTIVE_STATES, SandboxInstance
from .models import Conversation

logger = logging.getLogger(__name__)

SESSION_NAME = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32}")
PROJECT_NAME = re.compile(r"[1-9][0-9]{0,17}")
BATCH = 500
"""How many names are looked up in the database at once."""


@dataclass(frozen=True)
class Swept:
    """What one sweep removed, and what it tried to remove and could not."""

    sessions: list[str] = field(default_factory=list)
    projects: list[int] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def _names(directory: Path, shape: re.Pattern[str]) -> list[str]:
    try:
        listed = os.listdir(directory)
    except OSError:
        return []

    return sorted(name for name in listed if shape.fullmatch(name) is not None)


Clearer = Callable[[Path], None]
"""Empties a directory that the removing user is not allowed to empty, as the sandbox user left it."""


def _remove(path: Path, root: Path, clear: Clearer | None = None) -> bool:
    """Remove the directory and answer whether there was one; never follow a link or leave the root.

    What the sandbox user created is refused to the API's user, so on a refusal the directory is emptied
    by ``clear`` and then removed.
    """
    if path.is_symlink() or not path.is_dir():
        return False

    if not path.resolve().is_relative_to(root.resolve()):
        return False

    try:
        shutil.rmtree(path)
    except PermissionError:
        if clear is None:
            raise
        clear(path)
        shutil.rmtree(path)

    return True


async def _expired_sessions(db: AsyncSession, names: list[str], cutoff: datetime) -> list[str]:
    """The conversations among the names that were deleted before the cutoff and have no live container."""
    found: list[str] = []
    for start in range(0, len(names), BATCH):
        query = select(Conversation.id).where(
            Conversation.id.in_(names[start : start + BATCH]),
            Conversation.is_deleted.is_(True),
            Conversation.deleted_at < cutoff,
            ~exists().where(SandboxInstance.conversation_id == Conversation.id, SandboxInstance.state.in_(ACTIVE_STATES)),
        )
        found += list((await db.execute(query)).scalars().all())

    return found


async def _expired_projects(db: AsyncSession, ids: list[int], cutoff: datetime) -> list[int]:
    """The projects among the ids deleted before the cutoff, with no live conversation and no live container."""
    found: list[int] = []
    for start in range(0, len(ids), BATCH):
        query = select(Project.id).where(
            Project.id.in_(ids[start : start + BATCH]),
            Project.is_deleted.is_(True),
            Project.deleted_at < cutoff,
            ~exists().where(Conversation.project_id == Project.id, Conversation.is_deleted.is_(False)),
            ~exists().where(
                SandboxInstance.conversation_id == Conversation.id,
                Conversation.project_id == Project.id,
                SandboxInstance.state.in_(ACTIVE_STATES),
            ),
        )
        found += list((await db.execute(query)).scalars().all())

    return found


async def _sweep(root: Path, names: list[str], keep: list[str], clear: Clearer | None) -> tuple[list[str], list[str]]:
    removed: list[str] = []
    failed: list[str] = []
    for name in names:
        if name not in keep:
            continue
        try:
            if await asyncio.to_thread(_remove, root / name, root, clear):
                removed.append(name)
        except OSError:
            logger.exception("could not remove %s", root / name)
            failed.append(name)

    return removed, failed


async def remove_expired(
    db: AsyncSession, data_dir: str, *, retention: timedelta, now: datetime | None = None, clear: Clearer | None = None
) -> Swept:
    """Remove the directories of conversations and projects deleted more than ``retention`` ago."""
    cutoff = (now or datetime.now(UTC)) - retention
    sessions_root = Path(data_dir) / "sessions"
    projects_root = Path(data_dir) / "projects"

    session_names = await asyncio.to_thread(_names, sessions_root, SESSION_NAME)
    due_sessions = await _expired_sessions(db, session_names, cutoff)
    removed_sessions, failed_sessions = await _sweep(sessions_root, session_names, due_sessions, clear)

    project_names = await asyncio.to_thread(_names, projects_root, PROJECT_NAME)
    due_projects = await _expired_projects(db, [int(name) for name in project_names], cutoff)
    removed_projects, failed_projects = await _sweep(projects_root, project_names, [str(item) for item in due_projects], clear)

    return Swept(
        sessions=removed_sessions,
        projects=[int(name) for name in removed_projects],
        failed=[f"sessions/{name}" for name in failed_sessions] + [f"projects/{name}" for name in failed_projects],
    )
