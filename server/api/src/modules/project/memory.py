"""A project's memory, read from the directory its sandboxes write it to.

A sandbox can put anything in that directory, including links to files outside it, so a name
is a plain file name and a file is opened without following links.
"""

import asyncio
import os
import re
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from . import policy
from .exceptions import MemoryFileNotFoundError, ProjectMembersOnlyError
from .schemas import MemoryFileContent, MemoryFileRead

INDEX = "MEMORY.md"
MAX_FILES = 200
MAX_BYTES = 256 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")


@dataclass(frozen=True)
class MemoryFile:
    """One file of the project's memory, as the memory area lists it."""

    name: str
    size: int
    updated_at: datetime
    revision: str


def _describe(name: str, info: os.stat_result) -> MemoryFile:
    return MemoryFile(
        name=name,
        size=info.st_size,
        updated_at=datetime.fromtimestamp(info.st_mtime, UTC),
        revision=f"{info.st_mtime_ns:x}-{info.st_size:x}",
    )


def list_files(directory: Path) -> list[MemoryFile]:
    """The regular files directly in the directory, the index first; nothing when there is no directory."""
    try:
        names = os.listdir(directory)
    except OSError:
        return []

    found: list[MemoryFile] = []
    for name in names:
        if NAME.fullmatch(name) is None:
            continue
        try:
            info = os.lstat(directory / name)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            found.append(_describe(name, info))

    found.sort(key=lambda item: (item.name != INDEX, item.name))

    return found[:MAX_FILES]


def read_file(directory: Path, name: str) -> tuple[MemoryFile, str] | None:
    """The file and its text, or ``None`` for a bad name, a link, a directory, a big file or non-text."""
    if NAME.fullmatch(name) is None:
        return None

    try:
        descriptor = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None

    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
        os.close(descriptor)
        return None

    with os.fdopen(descriptor, "rb") as handle:
        raw = handle.read(MAX_BYTES + 1)

    if len(raw) > MAX_BYTES:
        return None

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None

    return _describe(name, info), text


def project_memory_dir(data_dir: str, project_id: int) -> Path:
    """Where a project's memory is kept on the data volume, shared by the project's conversations."""
    return Path(data_dir) / "projects" / str(project_id) / "memory"


async def _members_only(db: AsyncSession, project_id: int, user_id: int) -> None:
    await policy.reachable(db, project_id, user_id)
    if await policy.role_of(db, project_id, user_id) is None:
        raise ProjectMembersOnlyError()


async def visible_files(db: AsyncSession, project_id: int, user_id: int, directory: Path) -> list[MemoryFileRead]:
    """The files of the project's memory, for a member of the project."""
    await _members_only(db, project_id, user_id)
    files = await asyncio.to_thread(list_files, directory)

    return [
        MemoryFileRead(name=item.name, size=item.size, updated_at=item.updated_at, revision=item.revision) for item in files
    ]


async def visible_file(db: AsyncSession, project_id: int, user_id: int, directory: Path, name: str) -> MemoryFileContent:
    """One file of the project's memory with its text, for a member of the project."""
    await _members_only(db, project_id, user_id)
    found = await asyncio.to_thread(read_file, directory, name)
    if found is None:
        raise MemoryFileNotFoundError()

    item, text = found

    return MemoryFileContent(name=item.name, size=item.size, updated_at=item.updated_at, revision=item.revision, content=text)
