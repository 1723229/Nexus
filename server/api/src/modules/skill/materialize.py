"""Putting a published skill version on the data volume, so a sandbox can mount it read-only.

A published version never changes, so its directory is named by the version id and, once written,
is used as it is. It is written beside its final place and renamed into it, so a sandbox started
while it is being written never sees half of it. Each file keeps the permission bits it was stored
with (the script needs its executable bit), widened to be readable by whoever the container runs as.
"""

import asyncio
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from filelock import FileLock
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import SkillFile
from .schemas import ResolvedSkill

DONE = ".nexus-complete"
"""Written last; a directory without it is a failed attempt and is made again."""

READABLE = 0o444
DIRECTORY_MODE = 0o755


@dataclass(frozen=True)
class Materialized:
    """A skill and where its files are on the volume, or ``None`` when it has none."""

    skill: ResolvedSkill
    directory: Path | None


def skills_root(data_dir: str) -> Path:
    return Path(data_dir) / "skills"


def version_dir(data_dir: str, version_id: int) -> Path:
    return skills_root(data_dir) / str(version_id)


def _inside(root: Path, relative: str) -> Path:
    """Where ``relative`` lands under ``root``, refusing anything that would land outside it."""
    target = (root / relative).resolve()
    if root.resolve() not in target.parents:
        raise ValueError("a skill file path leaves its directory")

    return target


def _write(directory: Path, files: list[tuple[str, int, bytes]]) -> None:
    staging = directory.parent.resolve() / f"{directory.name}.{uuid.uuid4().hex}.tmp"
    staging.mkdir(parents=True)
    try:
        staging.chmod(DIRECTORY_MODE)
        for relative, mode, content in files:
            target = _inside(staging, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            for parent in target.parents:
                if parent == staging:
                    break
                parent.chmod(DIRECTORY_MODE)
            target.write_bytes(content)
            target.chmod((mode & 0o777) | READABLE)

        (staging / DONE).write_text("")
        # Lock the stable sibling, not the directory we may have to replace.
        with FileLock(directory.with_suffix(".lock")):
            if (directory / DONE).exists():
                return
            if directory.exists():
                shutil.rmtree(directory)
            os.rename(staging, directory)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


async def materialize(db: AsyncSession, data_dir: str, skills: list[ResolvedSkill]) -> list[Materialized]:
    """Make each skill's files exist on the volume; a skill with no files needs no directory."""
    wanted = [skill for skill in skills if skill.files]
    contents: dict[int, list[tuple[str, int, bytes]]] = {}
    if wanted:
        found = await db.execute(
            select(SkillFile.version_id, SkillFile.path, SkillFile.mode, SkillFile.content)
            .where(SkillFile.version_id.in_([skill.version_id for skill in wanted]))
            .order_by(SkillFile.version_id, SkillFile.path)
        )
        for version_id, path, mode, content in found.all():
            contents.setdefault(version_id, []).append((path, mode, bytes(content)))

    placed: list[Materialized] = []
    for skill in skills:
        if not skill.files:
            placed.append(Materialized(skill, None))
            continue

        directory = version_dir(data_dir, skill.version_id)
        if not (directory / DONE).exists():
            directory.parent.mkdir(parents=True, exist_ok=True)
            directory.parent.chmod(DIRECTORY_MODE)
            await asyncio.to_thread(_write, directory, contents.get(skill.version_id, []))

        placed.append(Materialized(skill, directory))

    return placed
