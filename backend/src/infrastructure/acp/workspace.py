"""The directory an agent session works in, and the files the bridge puts there.

``path`` is the directory as the agent sees it, and is what the conversation stores as its session cwd.  The
bridge puts attachments into it; it never reads project files back.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Protocol


class Workspace(Protocol):
    @property
    def path(self) -> Path: ...

    async def write_file(self, name: str, data: bytes) -> str:
        """Store ``data`` under a safe form of ``name`` without replacing a file, and return the name it got."""


class LocalWorkspace:
    """A workspace on this machine's filesystem.  The directory exists once the object does."""

    def __init__(self, path: Path) -> None:
        if not path.is_absolute():
            raise ValueError(f"workspace path must be absolute: {path}")
        path.mkdir(parents=True, exist_ok=True)
        self._path = path

    @classmethod
    def for_conversation(cls, root: Path, project_id: int, conversation_id: int) -> LocalWorkspace:
        return cls(root / f"project-{project_id}" / f"conversation-{conversation_id}")

    @property
    def path(self) -> Path:
        return self._path

    async def write_file(self, name: str, data: bytes) -> str:
        base = Path(name.replace("\\", "/")).name
        if not base or base in {".", ".."} or "\x00" in base:
            raise ValueError("file name is invalid")
        return await asyncio.to_thread(self._write, base, data)

    def _write(self, base: str, data: bytes) -> str:
        target = self._reserve(base)
        try:
            target.write_bytes(data)
        except BaseException:
            # The file was created by this call, so one left half-written is removed.
            target.unlink(missing_ok=True)
            raise
        return target.name

    def _reserve(self, base: str) -> Path:
        """Create an empty file called ``base`` or, when that name is taken, the first free ``name (n).ext``."""
        stem, suffix = Path(base).stem or "attachment", Path(base).suffix
        candidate, counter = base, 2
        while True:
            target = self._path / candidate
            try:
                # Exclusive creation: two writers of the same name can never pick the same file.
                with target.open("xb"):
                    return target
            except FileExistsError:
                candidate, counter = f"{stem} ({counter}){suffix}", counter + 1
