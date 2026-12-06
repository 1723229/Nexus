"""Reading and writing skills, their versions, their files and the places they are in force.

Editing changes the one draft; publishing freezes it; a published version is never written again, and no
version is ever deleted. A write that touches several rows commits once, at the end. Only the global and
user scopes are open. Who may do what is decided in ``policy``.
"""

import base64
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from ..common.resource_selection import InvalidResourceSelection, ResourcePin
from . import policy
from .exceptions import (
    InvalidSkillPathError,
    NoDraftError,
    NotRollbackableError,
    SkillBindingNotFoundError,
    SkillFileNotFoundError,
    SkillNameTakenError,
    SkillNotFoundError,
    SkillTooLargeError,
    SkillVersionConflictError,
    SkillVersionNotFoundError,
)
from .files import clean_path, content_hash, sha256_hex
from .models import (
    MAX_FILE_BYTES,
    MAX_VERSION_BYTES,
    BindingScope,
    Skill,
    SkillBinding,
    SkillFile,
    SkillVersion,
    VersionSource,
    VersionStatus,
)
from .schemas import (
    DraftUpdate,
    ForkSkill,
    ResolvedSkill,
    SkillBindingCreate,
    SkillBindingRead,
    SkillBindingUpdate,
    SkillCreate,
    SkillFileIn,
    SkillFileRead,
    SkillRead,
    SkillUpdate,
    SkillVersionContent,
    SkillVersionRead,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _binding_read(binding: SkillBinding) -> SkillBindingRead:
    return SkillBindingRead.model_validate(binding, from_attributes=True)


def _visible(user_id: int) -> Any:
    """The bindings a caller may see: everybody's and their own."""
    return or_(
        SkillBinding.scope == BindingScope.GLOBAL.value,
        (SkillBinding.scope == BindingScope.USER.value) & (SkillBinding.user_id == user_id),
    )


async def _bindings_by_skill(
    db: AsyncSession, user_id: int, skill_ids: list[int] | None = None
) -> dict[int, list[SkillBinding]]:
    """The bindings the caller may see, grouped by skill; a deleted skill has none."""
    query = (
        select(SkillBinding)
        .join(Skill, Skill.id == SkillBinding.skill_id)
        .where(Skill.is_deleted.is_(False), _visible(user_id))
        .order_by(SkillBinding.id)
    )
    if skill_ids is not None:
        query = query.where(SkillBinding.skill_id.in_(skill_ids))

    grouped: dict[int, list[SkillBinding]] = {}
    for binding in (await db.execute(query)).scalars():
        grouped.setdefault(binding.skill_id, []).append(binding)

    return grouped


async def _file_metadata(db: AsyncSession, version_ids: list[int]) -> dict[int, list[SkillFileRead]]:
    found = await db.execute(
        select(SkillFile.version_id, SkillFile.path, SkillFile.mode, SkillFile.size, SkillFile.sha256)
        .where(SkillFile.version_id.in_(version_ids))
        .order_by(SkillFile.version_id, SkillFile.path)
    )
    grouped: dict[int, list[SkillFileRead]] = {}
    for version_id, path, mode, size, sha in found.all():
        grouped.setdefault(version_id, []).append(SkillFileRead(path=path, mode=mode, size=size, sha256=sha))

    return grouped


def _version_read(version: SkillVersion, files: list[SkillFileRead]) -> SkillVersionRead:
    return SkillVersionRead(
        id=version.id,
        skill_id=version.skill_id,
        version=version.version,
        status=VersionStatus(version.status).value,
        description=version.description,
        content_hash=version.content_hash,
        category=version.category,
        triggers=version.triggers,
        source_ref=version.source_ref,
        source=version.source,
        note=version.note,
        parent_version_id=version.parent_version_id,
        created_by=version.created_by,
        created_at=version.created_at,
        published_at=version.published_at,
        files=files,
    )


def _checked_files(content: str, files: list[SkillFileIn]) -> list[tuple[str, int, bytes]]:
    """The files as (path, mode, bytes), after the path and size rules; the content counts toward the version."""
    content_size = len(content.encode())
    if content_size > MAX_FILE_BYTES:
        raise SkillTooLargeError()

    total = content_size
    seen: set[str] = set()
    checked: list[tuple[str, int, bytes]] = []
    for item in files:
        path = clean_path(item.path)
        if path.casefold() in seen:
            raise InvalidSkillPathError()
        seen.add(path.casefold())

        data = item.data()
        if len(data) > MAX_FILE_BYTES:
            raise SkillTooLargeError()
        total += len(data)
        checked.append((path, item.mode, data))

    if any(str(parent).casefold() in seen for path, _, _ in checked for parent in PurePosixPath(path).parents):
        raise InvalidSkillPathError()
    if total > MAX_VERSION_BYTES:
        raise SkillTooLargeError()

    return checked


def _file_row(version_id: int, path: str, mode: int, data: bytes) -> SkillFile:
    return SkillFile(version_id=version_id, path=path, mode=mode, size=len(data), sha256=sha256_hex(data), content=data)


class SkillService:
    """Everything a caller can do to a skill."""

    async def _commit(self, db: AsyncSession, error: type[Exception] = SkillNameTakenError) -> None:
        try:
            await db.commit()
        except IntegrityError as collision:
            await db.rollback()
            raise error() from collision

    async def _definition(self, skill_id: int, user_id: int, db: AsyncSession, *, lock: bool = False) -> Skill:
        """The live skill, when the caller sees one of its bindings; otherwise 404."""
        grouped = await _bindings_by_skill(db, user_id, [skill_id])
        if skill_id not in grouped:
            raise SkillNotFoundError()

        query = select(Skill).where(Skill.id == skill_id, Skill.is_deleted.is_(False))
        if lock:
            query = query.with_for_update()
        skill = (await db.execute(query)).scalar_one_or_none()
        if skill is None:
            raise SkillNotFoundError()

        return skill

    async def _versions(self, db: AsyncSession, skill_id: int) -> list[SkillVersion]:
        found = await db.execute(select(SkillVersion).where(SkillVersion.skill_id == skill_id).order_by(SkillVersion.version))

        return list(found.scalars())

    async def _read(
        self, skill: Skill, bindings: list[SkillBinding], user_id: int, is_superuser: bool, db: AsyncSession
    ) -> SkillRead:
        versions = await self._versions(db, skill.id)
        published = next((v for v in versions if v.status == VersionStatus.PUBLISHED.value), None)
        draft = next((v for v in versions if v.status == VersionStatus.DRAFT.value), None)
        shown = None
        if published is not None:
            files = await _file_metadata(db, [published.id])
            shown = _version_read(published, files.get(published.id, []))

        return SkillRead(
            id=skill.id,
            name=skill.name,
            created_by=skill.created_by,
            created_at=skill.created_at,
            updated_at=skill.updated_at,
            published=shown,
            has_draft=draft is not None and policy.can_write_definition(skill.created_by, user_id, is_superuser),
            bindings=[_binding_read(b) for b in bindings],
        )

    async def _reread(self, skill_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> SkillRead:
        skill = await self._definition(skill_id, user_id, db)
        grouped = await _bindings_by_skill(db, user_id, [skill_id])

        return await self._read(skill, grouped[skill_id], user_id, is_superuser, db)

    async def list_visible(self, user_id: int, is_superuser: bool, db: AsyncSession) -> list[SkillRead]:
        """The skills the caller can see through at least one binding, oldest first."""
        grouped = await _bindings_by_skill(db, user_id)
        if not grouped:
            return []

        found = await db.execute(select(Skill).where(Skill.id.in_(list(grouped))).order_by(Skill.id))

        return [await self._read(skill, grouped[skill.id], user_id, is_superuser, db) for skill in found.scalars()]

    async def get_visible(self, skill_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> SkillRead:
        return await self._reread(skill_id, user_id, is_superuser, db)

    async def create(
        self,
        payload: SkillCreate,
        user_id: int,
        is_superuser: bool,
        db: AsyncSession,
        *,
        source: str = VersionSource.MANUAL.value,
        source_ref: str | None = None,
        parent_version_id: int | None = None,
    ) -> SkillRead:
        """Define a skill, give it a first draft, and put it in force in one scope, in one transaction."""
        policy.require_binding_write(payload.scope, is_superuser)
        checked = _checked_files(payload.content, payload.files)

        skill = Skill(name=payload.name, created_by=user_id)
        db.add(skill)
        await db.flush()

        version = SkillVersion(
            skill_id=skill.id,
            version=1,
            created_by=user_id,
            content=payload.content,
            content_hash=content_hash(payload.content),
            description=payload.description,
            triggers=payload.triggers,
            category=payload.category,
            source=source,
            source_ref=source_ref,
            parent_version_id=parent_version_id,
        )
        db.add(version)
        await db.flush()
        db.add_all(_file_row(version.id, *item) for item in checked)

        db.add(
            SkillBinding(
                skill_id=skill.id,
                scope=payload.scope,
                name=payload.name,
                user_id=user_id if payload.scope == "user" else None,
                enabled=payload.enabled,
            )
        )
        await self._commit(db)

        return await self._reread(skill.id, user_id, is_superuser, db)

    async def fork(self, skill_id: int, payload: ForkSkill, user_id: int, is_superuser: bool, db: AsyncSession) -> SkillRead:
        skill = await self._definition(skill_id, user_id, db)
        version = await self._version(skill, payload.version, user_id, is_superuser, db)
        if version.status == VersionStatus.DRAFT.value:
            raise SkillVersionNotFoundError()
        rows = await db.scalars(select(SkillFile).where(SkillFile.version_id == version.id))
        files = [SkillFileIn(path=f.path, mode=f.mode, content_base64=base64.b64encode(f.content).decode()) for f in rows]
        copy = SkillCreate(
            name=payload.name,
            content=version.content,
            description=version.description,
            files=files,
            category=version.category,
            triggers=version.triggers,
        )
        return await self.create(copy, user_id, is_superuser, db, parent_version_id=version.id)

    async def rename(
        self, skill_id: int, payload: SkillUpdate, user_id: int, is_superuser: bool, db: AsyncSession
    ) -> SkillRead:
        skill = await self._definition(skill_id, user_id, db, lock=True)
        policy.require_definition_write(skill.created_by, user_id, is_superuser)
        if payload.name is not None and payload.name != skill.name:
            skill.name = payload.name
            skill.updated_at = _now()
            try:
                await db.execute(update(SkillBinding).where(SkillBinding.skill_id == skill.id).values(name=payload.name))
            except IntegrityError as collision:
                await db.rollback()
                raise SkillNameTakenError() from collision
            await self._commit(db)

        return await self._reread(skill_id, user_id, is_superuser, db)

    async def remove(self, skill_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> None:
        """Soft delete a skill after removing its bindings, in one transaction; its versions stay."""
        skill = await self._definition(skill_id, user_id, db, lock=True)
        policy.require_definition_write(skill.created_by, user_id, is_superuser)

        await db.execute(delete(SkillBinding).where(SkillBinding.skill_id == skill.id))
        skill.is_deleted = True
        skill.deleted_at = _now()
        await db.commit()

    async def list_versions(self, skill_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> list[SkillVersionRead]:
        """The versions the caller may see: a draft only to somebody who may change the skill."""
        skill = await self._definition(skill_id, user_id, db)
        writer = policy.can_write_definition(skill.created_by, user_id, is_superuser)
        versions = [v for v in await self._versions(db, skill_id) if writer or v.status != VersionStatus.DRAFT.value]
        files = await _file_metadata(db, [v.id for v in versions])

        return [_version_read(v, files.get(v.id, [])) for v in versions]

    async def _version(self, skill: Skill, version: int, user_id: int, is_superuser: bool, db: AsyncSession) -> SkillVersion:
        found = (
            await db.execute(select(SkillVersion).where(SkillVersion.skill_id == skill.id, SkillVersion.version == version))
        ).scalar_one_or_none()
        hidden = found is not None and found.status == VersionStatus.DRAFT.value
        if found is None or (hidden and not policy.can_write_definition(skill.created_by, user_id, is_superuser)):
            raise SkillVersionNotFoundError()

        return found

    async def get_version(
        self, skill_id: int, version: int, user_id: int, is_superuser: bool, db: AsyncSession
    ) -> SkillVersionContent:
        skill = await self._definition(skill_id, user_id, db)
        row = await self._version(skill, version, user_id, is_superuser, db)
        files = await _file_metadata(db, [row.id])

        return SkillVersionContent(**_version_read(row, files.get(row.id, [])).model_dump(), content=row.content)

    async def get_file(
        self, skill_id: int, version: int, path: str, user_id: int, is_superuser: bool, db: AsyncSession
    ) -> SkillFile:
        skill = await self._definition(skill_id, user_id, db)
        row = await self._version(skill, version, user_id, is_superuser, db)
        found = (
            await db.execute(select(SkillFile).where(SkillFile.version_id == row.id, SkillFile.path == path))
        ).scalar_one_or_none()
        if found is None:
            raise SkillFileNotFoundError()

        return found

    async def edit_draft(
        self, skill_id: int, payload: DraftUpdate, user_id: int, is_superuser: bool, db: AsyncSession
    ) -> SkillVersionRead:
        """Change the draft; only a draft can change."""
        skill = await self._definition(skill_id, user_id, db, lock=True)
        policy.require_definition_write(skill.created_by, user_id, is_superuser)
        versions = await self._versions(db, skill_id)
        draft = next((v for v in versions if v.status == VersionStatus.DRAFT.value), None)
        if draft is None:
            await db.rollback()
            if versions:
                raise NoDraftError()
            raise SkillVersionNotFoundError()

        sent = payload.model_fields_set
        content = payload.content if payload.content is not None else draft.content
        if payload.files is not None:
            checked = _checked_files(content, payload.files)
            await db.execute(delete(SkillFile).where(SkillFile.version_id == draft.id))
            db.add_all(_file_row(draft.id, *item) for item in checked)
        else:
            kept = (
                await db.execute(select(func.coalesce(func.sum(SkillFile.size), 0)).where(SkillFile.version_id == draft.id))
            ).scalar_one()
            if len(content.encode()) > MAX_FILE_BYTES or len(content.encode()) + int(kept) > MAX_VERSION_BYTES:
                await db.rollback()
                raise SkillTooLargeError()

        if payload.content is not None:
            draft.content = payload.content
            draft.content_hash = content_hash(payload.content)
        if "description" in sent:
            draft.description = payload.description
        if "category" in sent:
            draft.category = payload.category
        if payload.triggers is not None:
            draft.triggers = payload.triggers
        if "note" in sent:
            draft.note = payload.note
        draft.updated_at = _now()
        await self._commit(db, SkillVersionConflictError)
        await db.refresh(draft)
        files = await _file_metadata(db, [draft.id])

        return _version_read(draft, files.get(draft.id, []))

    async def start_draft(self, skill_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> SkillVersionRead:
        """Open a new draft as a copy of the published version, content and files."""
        skill = await self._definition(skill_id, user_id, db, lock=True)
        policy.require_definition_write(skill.created_by, user_id, is_superuser)
        versions = await self._versions(db, skill_id)
        if any(v.status == VersionStatus.DRAFT.value for v in versions):
            await db.rollback()
            raise SkillVersionConflictError()

        base = next((v for v in versions if v.status == VersionStatus.PUBLISHED.value), None)
        if base is None:
            await db.rollback()
            raise SkillVersionNotFoundError()

        draft = SkillVersion(
            skill_id=skill.id,
            version=max(v.version for v in versions) + 1,
            created_by=user_id,
            content=base.content,
            content_hash=base.content_hash,
            description=base.description,
            category=base.category,
            triggers=list(base.triggers),
            source_ref=base.source_ref,
            source=base.source,
            parent_version_id=base.id,
        )
        db.add(draft)
        await db.flush()
        copied = await db.execute(select(SkillFile).where(SkillFile.version_id == base.id))
        db.add_all(_file_row(draft.id, f.path, f.mode, f.content) for f in copied.scalars())
        await self._commit(db, SkillVersionConflictError)
        await db.refresh(draft)
        files = await _file_metadata(db, [draft.id])

        return _version_read(draft, files.get(draft.id, []))

    async def publish(self, skill_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> SkillVersionRead:
        """Freeze the draft as the published version; the one published before it is archived."""
        skill = await self._definition(skill_id, user_id, db, lock=True)
        policy.require_definition_write(skill.created_by, user_id, is_superuser)
        versions = await self._versions(db, skill_id)
        draft = next((v for v in versions if v.status == VersionStatus.DRAFT.value), None)
        if draft is None:
            await db.rollback()
            raise NoDraftError()

        await self._archive_published(db, versions)
        draft.status = VersionStatus.PUBLISHED.value
        draft.published_at = _now()
        draft.updated_at = _now()
        skill.updated_at = _now()
        await self._commit(db, SkillVersionConflictError)
        await db.refresh(draft)
        files = await _file_metadata(db, [draft.id])

        return _version_read(draft, files.get(draft.id, []))

    async def _archive_published(self, db: AsyncSession, versions: list[SkillVersion]) -> None:
        """Archive the published version and flush, so the one-published index is clear before another is set."""
        for version in versions:
            if version.status == VersionStatus.PUBLISHED.value:
                version.status = VersionStatus.ARCHIVED.value
                version.updated_at = _now()
        await db.flush()

    async def rollback(
        self, skill_id: int, version: int, user_id: int, is_superuser: bool, db: AsyncSession
    ) -> SkillVersionRead:
        """Put an archived version back in force; the published one is archived."""
        skill = await self._definition(skill_id, user_id, db, lock=True)
        policy.require_definition_write(skill.created_by, user_id, is_superuser)
        versions = await self._versions(db, skill_id)
        target = next((v for v in versions if v.version == version), None)
        if target is None:
            await db.rollback()
            raise SkillVersionNotFoundError()
        if target.status != VersionStatus.ARCHIVED.value:
            await db.rollback()
            raise NotRollbackableError()

        await self._archive_published(db, versions)
        target.status = VersionStatus.PUBLISHED.value
        target.published_at = _now()
        target.updated_at = _now()
        skill.updated_at = _now()
        await self._commit(db, SkillVersionConflictError)
        await db.refresh(target)
        files = await _file_metadata(db, [target.id])

        return _version_read(target, files.get(target.id, []))

    async def bind(
        self, skill_id: int, payload: SkillBindingCreate, user_id: int, is_superuser: bool, db: AsyncSession
    ) -> SkillRead:
        """Put a skill in force in one more scope; a global binding takes only a skill of the caller's."""
        skill = await self._definition(skill_id, user_id, db)
        policy.require_binding_write(payload.scope, is_superuser)
        if payload.scope != "user":
            policy.require_definition_write(skill.created_by, user_id, is_superuser)

        db.add(
            SkillBinding(
                skill_id=skill.id,
                scope=payload.scope,
                name=skill.name,
                user_id=user_id if payload.scope == "user" else None,
                enabled=payload.enabled,
            )
        )
        await self._commit(db)

        return await self._reread(skill_id, user_id, is_superuser, db)

    async def _binding(self, binding_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> SkillBinding:
        binding = await db.get(SkillBinding, binding_id)
        if binding is None:
            raise SkillBindingNotFoundError()

        grouped = await _bindings_by_skill(db, user_id, [binding.skill_id])
        if binding.id not in {seen.id for seen in grouped.get(binding.skill_id, [])}:
            raise SkillBindingNotFoundError()

        policy.require_binding_write(binding.scope, is_superuser)

        return binding

    async def switch(
        self, binding_id: int, payload: SkillBindingUpdate, user_id: int, is_superuser: bool, db: AsyncSession
    ) -> SkillBindingRead:
        binding = await self._binding(binding_id, user_id, is_superuser, db)
        binding.enabled = payload.enabled
        binding.updated_at = _now()
        await db.commit()
        await db.refresh(binding)

        return _binding_read(binding)

    async def unbind(self, binding_id: int, user_id: int, is_superuser: bool, db: AsyncSession) -> None:
        binding = await self._binding(binding_id, user_id, is_superuser, db)
        await db.delete(binding)
        await db.commit()


async def resolve_for_session(db: AsyncSession, user_id: int, pins: list[ResourcePin] | None = None) -> list[ResolvedSkill]:
    """The skills a new session of this account carries: enabled, with a published version, the account's own over global.

    A personal off masks its global default. Explicit pins apply to this creation only.
    """
    personal = aliased(SkillBinding)
    masked = exists().where(
        personal.scope == "user", personal.user_id == user_id, personal.name == SkillBinding.name, personal.enabled.is_(False)
    )
    found = await db.execute(
        select(SkillBinding, Skill, SkillVersion)
        .join(Skill, Skill.id == SkillBinding.skill_id)
        .join(
            SkillVersion,
            (SkillVersion.skill_id == Skill.id) & (SkillVersion.status == VersionStatus.PUBLISHED.value),
        )
        .where(Skill.is_deleted.is_(False), _visible(user_id), ~masked)
        .order_by(SkillBinding.id)
    )

    merged: dict[str, tuple[SkillBinding, Skill, SkillVersion]] = {}
    for binding, skill, version in found.all():
        held = merged.get(binding.name)
        if held is None or (held[0].scope == BindingScope.GLOBAL.value and binding.scope == BindingScope.USER.value):
            merged[binding.name] = (binding, skill, version)

    merged = {name: row for name, row in merged.items() if row[0].enabled}
    if pins:
        rows = await db.execute(
            select(SkillBinding, Skill, SkillVersion)
            .join(Skill, Skill.id == SkillBinding.skill_id)
            .join(SkillVersion, SkillVersion.skill_id == Skill.id)
            .where(
                _visible(user_id),
                Skill.is_deleted.is_(False),
                SkillVersion.status != VersionStatus.DRAFT.value,
                SkillVersion.id.in_([pin.version_id for pin in pins]),
            )
            .order_by(SkillBinding.scope)
        )
        available = {(skill.id, version.id): (binding, skill, version) for binding, skill, version in rows.all()}
        selected = set()
        for pin in pins:
            row = available.get((pin.resource_id, pin.version_id))
            if row is None or row[0].name in selected:
                raise InvalidResourceSelection()
            selected.add(row[0].name)
            merged[row[0].name] = row

    files = await _file_metadata(db, [version.id for _, _, version in merged.values()])

    return [
        ResolvedSkill(
            skill_id=skill.id,
            version_id=version.id,
            version=version.version,
            scope=binding.scope,
            name=binding.name,
            description=version.description,
            content=version.content,
            content_hash=version.content_hash,
            files=files.get(version.id, []),
        )
        for binding, skill, version in sorted(merged.values(), key=lambda item: item[0].name)
    ]
