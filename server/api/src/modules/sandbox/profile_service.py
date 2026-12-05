"""Sandbox profiles: what administrators write, build and make the default, and what a conversation starts from."""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import docker
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.database.session import local_session
from ..conversation.models import Conversation
from .build import BuildFailedError, build, build_context, check_dockerfile, image_tag
from .exceptions import (
    SandboxProfileAdminOnlyError,
    SandboxProfileBuildingError,
    SandboxProfileInUseError,
    SandboxProfileNameTakenError,
    SandboxProfileNotBuiltError,
    SandboxProfileNotFoundError,
    SandboxProfileNotReadyError,
)
from .models import BuildStatus, SandboxInstance, SandboxProfile
from .profile_schemas import (
    SandboxProfileCreate,
    SandboxProfileRead,
    SandboxProfileSummary,
    SandboxProfileUpdate,
)

logger = logging.getLogger(__name__)

WRITE_LOCK = 0x53424F58_50524F46
"""Serialises profile writes, so two administrators cannot both make a profile the default."""

STALE_BUILD = timedelta(minutes=30)
"""A build still marked as running after this long was lost with its process; it may be started again."""

_running: set[asyncio.Task[None]] = set()


@dataclass(frozen=True)
class Chosen:
    """What a conversation starts from: the profile's image and limits, or the platform's own."""

    image: str
    profile_id: int | None = None
    cpu_millicores: int | None = None
    memory_mib: int | None = None
    pids_limit: int | None = None
    environment: dict[str, str] = field(default_factory=dict)


def _require_admin(is_superuser: bool) -> None:
    if not is_superuser:
        raise SandboxProfileAdminOnlyError()


async def _get(db: AsyncSession, profile_id: int) -> SandboxProfile:
    found = await db.get(SandboxProfile, profile_id)
    if found is None:
        raise SandboxProfileNotFoundError()

    return found


async def _commit(db: AsyncSession) -> None:
    try:
        await db.commit()
    except IntegrityError as error:
        await db.rollback()
        raise SandboxProfileNameTakenError() from error


def _is_building(row: SandboxProfile) -> bool:
    if row.build_status != BuildStatus.BUILDING.value:
        return False
    started = row.build_started_at

    return started is None or datetime.now(UTC) - started < STALE_BUILD


class SandboxProfileService:
    """The profile rules; the routes only translate."""

    async def list(self, db: AsyncSession, *, is_superuser: bool) -> list[SandboxProfileSummary] | list[SandboxProfileRead]:
        """Everything for an administrator; for anyone else the profiles that can be started from."""
        query = select(SandboxProfile).order_by(SandboxProfile.id)
        if not is_superuser:
            query = query.where(SandboxProfile.build_status == BuildStatus.READY.value)
        rows = (await db.execute(query)).scalars().all()
        if is_superuser:
            return [SandboxProfileRead.model_validate(row) for row in rows]

        return [SandboxProfileSummary.model_validate(row) for row in rows]

    async def get(self, db: AsyncSession, profile_id: int, *, is_superuser: bool) -> SandboxProfileRead:
        _require_admin(is_superuser)

        return SandboxProfileRead.model_validate(await _get(db, profile_id))

    async def create(
        self, db: AsyncSession, payload: SandboxProfileCreate, user_id: int, *, is_superuser: bool, base_image: str
    ) -> SandboxProfileRead:
        _require_admin(is_superuser)
        check_dockerfile(payload.dockerfile, base_image)
        row = SandboxProfile(
            name=payload.name,
            created_by=user_id,
            description=payload.description,
            dockerfile=payload.dockerfile,
            build_files=dict(payload.build_files),
            environment=dict(payload.environment),
            cpu_millicores=payload.cpu_millicores,
            memory_mib=payload.memory_mib,
            pids_limit=payload.pids_limit,
        )
        db.add(row)
        await _commit(db)
        await db.refresh(row)

        return SandboxProfileRead.model_validate(row)

    async def change(
        self, db: AsyncSession, profile_id: int, payload: SandboxProfileUpdate, *, is_superuser: bool, base_image: str
    ) -> SandboxProfileRead:
        _require_admin(is_superuser)
        await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": WRITE_LOCK})
        row = await _get(db, profile_id)
        sent = payload.model_fields_set

        if _is_building(row) and sent & {"dockerfile", "build_files"}:
            raise SandboxProfileBuildingError()

        content_changed = False
        if "dockerfile" in sent and payload.dockerfile is not None:
            check_dockerfile(payload.dockerfile, base_image)
            content_changed = content_changed or payload.dockerfile != row.dockerfile
            row.dockerfile = payload.dockerfile
        if "build_files" in sent and payload.build_files is not None:
            content_changed = content_changed or payload.build_files != row.build_files
            row.build_files = dict(payload.build_files)
        for name in ("name", "description", "cpu_millicores", "memory_mib", "pids_limit"):
            if name in sent:
                setattr(row, name, getattr(payload, name))
        if "environment" in sent and payload.environment is not None:
            row.environment = dict(payload.environment)

        if content_changed:
            row.build_status = BuildStatus.NONE.value
            row.image_tag = None
            row.image_digest = None
            row.build_log = None

        if payload.is_default is True:
            if row.build_status != BuildStatus.READY.value:
                await db.rollback()
                raise SandboxProfileNotBuiltError()
            await db.execute(update(SandboxProfile).where(SandboxProfile.id != row.id).values(is_default=False))
            row.is_default = True
        elif payload.is_default is False:
            row.is_default = False

        row.updated_at = datetime.now(UTC)
        await _commit(db)
        await db.refresh(row)

        return SandboxProfileRead.model_validate(row)

    async def remove(self, db: AsyncSession, profile_id: int, *, is_superuser: bool) -> None:
        _require_admin(is_superuser)
        row = await db.get(SandboxProfile, profile_id, with_for_update=True, populate_existing=True)
        if row is None:
            raise SandboxProfileNotFoundError()
        if _is_building(row):
            raise SandboxProfileBuildingError()

        used = await db.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.sandbox_profile_id == row.id, Conversation.is_deleted.is_(False))
        )
        if used:
            raise SandboxProfileInUseError()

        retired = select(Conversation.id).where(Conversation.is_deleted.is_(True))
        await db.execute(
            update(SandboxInstance)
            .where(SandboxInstance.profile_id == row.id, SandboxInstance.conversation_id.in_(retired))
            .values(profile_id=None)
        )
        await db.execute(
            update(Conversation)
            .where(Conversation.is_deleted.is_(True), Conversation.sandbox_profile_id == row.id)
            .values(sandbox_profile_id=None)
        )
        await db.execute(delete(SandboxProfile).where(SandboxProfile.id == row.id))
        await _commit(db)

    async def start_build(
        self, db: AsyncSession, profile_id: int, *, is_superuser: bool, base_image: str
    ) -> SandboxProfileRead:
        """Mark the profile as building and build it in the background; answers at once with the new status."""
        _require_admin(is_superuser)
        await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": WRITE_LOCK})
        row = await _get(db, profile_id)
        if _is_building(row):
            await db.rollback()
            raise SandboxProfileBuildingError()

        check_dockerfile(row.dockerfile, base_image)
        row.build_status = BuildStatus.BUILDING.value
        row.build_started_at = datetime.now(UTC)
        row.build_log = None
        row.updated_at = row.build_started_at
        await db.commit()
        await db.refresh(row)

        task = asyncio.create_task(run_build(row.id))
        _running.add(task)
        task.add_done_callback(_running.discard)

        return SandboxProfileRead.model_validate(row)

    async def choose(self, db: AsyncSession, requested: int | None, base_image: str) -> Chosen:
        """The profile a conversation starts from: the one asked for, else the default, else the platform's own image.

        Raises:
            SandboxProfileNotFoundError: The one asked for does not exist.
            SandboxProfileNotReadyError: The one asked for has no built image.
        """
        row: SandboxProfile | None
        if requested is not None:
            row = await db.get(SandboxProfile, requested, with_for_update={"read": True, "key_share": True})
            if row is None:
                raise SandboxProfileNotFoundError()
            if row.build_status != BuildStatus.READY.value or not row.image_tag:
                raise SandboxProfileNotReadyError()
        else:
            row = await db.scalar(
                select(SandboxProfile)
                .where(SandboxProfile.is_default, SandboxProfile.build_status == BuildStatus.READY.value)
                .with_for_update(read=True, key_share=True)
            )

        if row is None or not row.image_tag:
            return Chosen(image=base_image)

        return Chosen(
            image=row.image_tag,
            profile_id=row.id,
            cpu_millicores=row.cpu_millicores,
            memory_mib=row.memory_mib,
            pids_limit=row.pids_limit,
            environment=dict(row.environment),
        )


async def _finish(profile_id: int, values: dict[str, Any]) -> None:
    async with local_session() as db:
        await db.execute(update(SandboxProfile).where(SandboxProfile.id == profile_id).values(**values))
        await db.commit()


async def run_build(profile_id: int) -> None:
    """Build one profile and record how it went; never raises, since nobody is waiting on it."""
    try:
        async with local_session() as db:
            row = await _get(db, profile_id)
            tag = image_tag(row.name, row.dockerfile, row.build_files)
            context = build_context(row.dockerfile, row.build_files)

        client = docker.from_env()
        try:
            built = await asyncio.to_thread(build, client, tag, context)
        finally:
            client.close()

        await _finish(
            profile_id,
            {
                "build_status": BuildStatus.READY.value,
                "image_tag": tag,
                "image_digest": built.image_id,
                "build_log": built.log,
                "probed_at": datetime.now(UTC),
                "updated_at": datetime.now(UTC),
            },
        )
    except BuildFailedError as error:
        await _finish(
            profile_id,
            {"build_status": BuildStatus.FAILED.value, "build_log": error.log, "updated_at": datetime.now(UTC)},
        )
    except Exception as error:
        logger.exception("building sandbox profile %s failed unexpectedly", profile_id)
        await _finish(
            profile_id,
            {
                "build_status": BuildStatus.FAILED.value,
                "build_log": f"the build could not run: {type(error).__name__}",
                "updated_at": datetime.now(UTC),
            },
        )
