from pathlib import PurePosixPath
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import get_settings
from ...infrastructure.object_storage import ObjectStorage, build_object_storage
from ..common.exceptions import ResourceNotFoundError, StorageUnavailableError, ValidationError
from .lifecycle import SkillState, can_transition
from .models import Skill, SkillEvaluation, SkillFile, SkillVersion
from .schemas import NativeSkillUpdate, SkillCreate, SkillEvaluationCreate, SkillEvolutionCreate

MAX_SKILL_FILE_BYTES = 10 * 1024 * 1024
EXECUTABLE_SUFFIXES = {".sh", ".bash", ".py", ".js", ".ts", ".ps1", ".bat"}
TEXT_MIME_TYPES = {"application/json", "application/xml", "application/javascript"}


def normalize_relative_path(value: str) -> str:
    path = value.replace("\\", "/").strip()
    if not path or path.startswith("/"):
        raise ValidationError("relativePath must be a non-empty relative path")
    parts = PurePosixPath(path).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ValidationError("relativePath contains an invalid segment")
    normalized = "/".join(parts)
    if len(normalized) > 500:
        raise ValidationError("relativePath is too long")
    return normalized


def file_category(relative_path: str, mime_type: str) -> str:
    suffix = PurePosixPath(relative_path).suffix.lower()
    if suffix in {".md", ".mdx", ".txt", ".rst"} or mime_type.startswith("text/"):
        return "document"
    if suffix in EXECUTABLE_SUFFIXES:
        return "script"
    if mime_type.startswith("image/"):
        return "image"
    if mime_type.startswith("audio/"):
        return "audio"
    if mime_type.startswith("video/"):
        return "video"
    return "file"


def is_binary_mime(mime_type: str) -> bool:
    return not (mime_type.startswith("text/") or mime_type in TEXT_MIME_TYPES)


class SkillService:
    def __init__(self, storage: ObjectStorage | None = None) -> None:
        self.storage = storage or build_object_storage()
        self.max_file_size = min(get_settings().MAX_UPLOAD_SIZE_BYTES, MAX_SKILL_FILE_BYTES)

    async def _save_version(self, db: AsyncSession, skill: Skill, content: str, parent: SkillVersion | None) -> SkillVersion:
        """Store what its owner just saved as the skill's live version.

        A skill the chat client saves is meant to be used at once, and the client has no step in which a person scores and
        publishes a version, so a saved version is published as it is and the one it replaces is archived: a skill has one live
        version.  Evaluation and publishing stay the way for versions that are proposed rather than saved (``evolve``).
        """
        version = SkillVersion(
            skill_id=skill.id,
            parent_version_id=parent.id if parent is not None else None,
            version=(parent.version if parent is not None else 0) + 1,
            content=content,
            state=SkillState.PUBLISHED.value,
        )
        db.add(version)
        await db.flush()
        await self._archive_others(db, version)
        return version

    @staticmethod
    async def _archive_others(db: AsyncSession, live: SkillVersion) -> None:
        """A skill has one live version: the others it had are archived when ``live`` becomes it."""
        await db.execute(
            update(SkillVersion)
            .where(
                SkillVersion.skill_id == live.skill_id,
                SkillVersion.state == SkillState.PUBLISHED.value,
                SkillVersion.id != live.id,
            )
            .values(state=SkillState.ARCHIVED.value)
            .execution_options(synchronize_session=False)
        )

    async def create(self, values: SkillCreate, user_id: int, db: AsyncSession) -> tuple[Skill, SkillVersion]:
        skill = Skill(created_by=user_id, name=values.name, description=values.description)
        db.add(skill)
        await db.flush()
        version = await self._save_version(db, skill, values.content, None)
        await db.commit()
        await db.refresh(skill)
        await db.refresh(version)
        return skill, version

    async def list_skills(self, user_id: int, db: AsyncSession) -> list[Skill]:
        result = await db.execute(select(Skill).where(Skill.created_by == user_id).order_by(Skill.id))
        return list(result.scalars().all())

    async def get(self, skill_id: int, user_id: int, db: AsyncSession) -> Skill:
        return await self._skill(skill_id, user_id, db)

    async def update_native(
        self, skill_id: int, values: NativeSkillUpdate, user_id: int, db: AsyncSession
    ) -> tuple[Skill, SkillVersion]:
        skill = await self._skill(skill_id, user_id, db)
        current = await self.latest_version(skill_id, user_id, db)
        current_version = current.version if current is not None else 0
        if values.expectedVersion is not None and values.expectedVersion != current_version:
            raise ValidationError("skill_version_conflict")
        if values.name is not None:
            skill.name = values.name
        if values.description is not None:
            skill.description = values.description
        if values.body is not None:
            version = await self._save_version(db, skill, values.body, current)
        elif current is not None:
            version = current
        else:
            version = SkillVersion(skill_id=skill.id, version=1, content="", state=SkillState.DRAFT.value)
            db.add(version)
        await db.commit()
        await db.refresh(skill)
        await db.refresh(version)
        return skill, version

    async def delete(self, skill_id: int, user_id: int, db: AsyncSession) -> None:
        skill = await self._skill(skill_id, user_id, db)
        files = list((await db.scalars(select(SkillFile).where(SkillFile.skill_id == skill.id))).all())
        await db.delete(skill)
        await db.commit()
        for file in files:
            try:
                await self.storage.delete(file.object_key)
            except Exception:
                continue

    async def latest_version(self, skill_id: int, user_id: int, db: AsyncSession) -> SkillVersion | None:
        await self._skill(skill_id, user_id, db)
        result = await db.scalars(
            select(SkillVersion).where(SkillVersion.skill_id == skill_id).order_by(SkillVersion.version.desc())
        )
        return result.first()

    async def versions(self, skill_id: int, user_id: int, db: AsyncSession) -> list[SkillVersion]:
        await self._skill(skill_id, user_id, db)
        result = await db.execute(select(SkillVersion).where(SkillVersion.skill_id == skill_id).order_by(SkillVersion.version))
        return list(result.scalars().all())

    async def evaluate(self, version_id: int, values: SkillEvaluationCreate, user_id: int, db: AsyncSession) -> SkillEvaluation:
        version = await self._version(version_id, user_id, db)
        if not can_transition(version.state, SkillState.EVALUATING):
            raise ValidationError("Skill version is not ready for evaluation")
        version.state = SkillState.EVALUATING.value
        evaluation = SkillEvaluation(
            skill_version_id=version.id,
            evaluator_id=user_id,
            score=values.score,
            feedback=values.feedback,
        )
        db.add(evaluation)
        await db.flush()
        version.state = SkillState.REVIEW.value
        await db.commit()
        await db.refresh(evaluation)
        return evaluation

    async def publish(self, version_id: int, user_id: int, db: AsyncSession) -> SkillVersion:
        version = await self._version(version_id, user_id, db)
        if not can_transition(version.state, SkillState.PUBLISHED):
            raise ValidationError("Skill version is not ready for publishing")
        evaluations = await db.scalar(
            select(func.count()).select_from(SkillEvaluation).where(SkillEvaluation.skill_version_id == version_id)
        )
        if evaluations == 0:
            raise ValidationError("A skill version needs an evaluation before publishing")
        version.state = SkillState.PUBLISHED.value
        await self._archive_others(db, version)
        await db.commit()
        await db.refresh(version)
        return version

    async def evolve(self, version_id: int, values: SkillEvolutionCreate, user_id: int, db: AsyncSession) -> SkillVersion:
        parent = await self._version(version_id, user_id, db)
        current = await db.scalar(select(func.max(SkillVersion.version)).where(SkillVersion.skill_id == parent.skill_id))
        version = SkillVersion(
            skill_id=parent.skill_id,
            parent_version_id=parent.id,
            version=(current or 0) + 1,
            content=values.content,
            state=SkillState.DRAFT.value,
        )
        db.add(version)
        await db.commit()
        await db.refresh(version)
        return version

    async def evaluations(self, version_id: int, user_id: int, db: AsyncSession) -> list[SkillEvaluation]:
        await self._version(version_id, user_id, db)
        result = await db.execute(
            select(SkillEvaluation).where(SkillEvaluation.skill_version_id == version_id).order_by(SkillEvaluation.id)
        )
        return list(result.scalars().all())

    async def archive(self, version_id: int, user_id: int, db: AsyncSession) -> SkillVersion:
        version = await self._version(version_id, user_id, db)
        if not can_transition(version.state, SkillState.ARCHIVED):
            raise ValidationError("Only a published skill version can be archived")
        version.state = SkillState.ARCHIVED.value
        await db.commit()
        await db.refresh(version)
        return version

    async def list_files(self, skill_id: int, user_id: int, db: AsyncSession) -> list[dict[str, object]]:
        skill = await self._skill(skill_id, user_id, db)
        latest = await db.scalar(
            select(SkillVersion).where(SkillVersion.skill_id == skill.id).order_by(SkillVersion.version.desc())
        )
        result = await db.execute(select(SkillFile).where(SkillFile.skill_id == skill.id).order_by(SkillFile.relative_path))
        files: list[dict[str, object]] = []
        if latest is not None:
            files.append(self._virtual_skill_file(skill, latest))
        files.extend(self._file_metadata(file) for file in result.scalars().all())
        return files

    async def read_file(
        self, skill_id: int, relative_path: str, user_id: int, db: AsyncSession
    ) -> tuple[dict[str, object], bytes]:
        skill = await self._skill(skill_id, user_id, db)
        normalized = normalize_relative_path(relative_path)
        file = await db.scalar(select(SkillFile).where(SkillFile.skill_id == skill.id, SkillFile.relative_path == normalized))
        if file is None and normalized == "SKILL.md":
            version = await db.scalar(
                select(SkillVersion).where(SkillVersion.skill_id == skill.id).order_by(SkillVersion.version.desc())
            )
            if version is not None:
                return self._virtual_skill_file(skill, version), version.content.encode("utf-8")
        if file is None:
            raise ResourceNotFoundError("Skill file not found")
        try:
            content = await self.storage.get(file.object_key)
        except (BotoCoreError, ClientError, OSError, TimeoutError) as error:
            raise StorageUnavailableError("File storage is temporarily unavailable.") from error
        return self._file_metadata(file), content

    async def upload_file(
        self,
        skill_id: int,
        relative_path: str,
        filename: str,
        mime_type: str,
        content: bytes,
        user_id: int,
        db: AsyncSession,
        expected_file_id: str | None = None,
    ) -> dict[str, object]:
        skill = await self._skill(skill_id, user_id, db)
        normalized = normalize_relative_path(relative_path)
        if len(content) > self.max_file_size:
            raise ValidationError(f"File exceeds the {self.max_file_size} byte upload limit")
        if normalized == "SKILL.md":
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ValidationError("SKILL.md must be UTF-8 text") from error
            latest = await db.scalar(
                select(SkillVersion).where(SkillVersion.skill_id == skill.id).order_by(SkillVersion.version.desc())
            )
            version = await self._save_version(db, skill, text, latest)
            await db.commit()
            await db.refresh(version)
            return self._virtual_skill_file(skill, version)

        existing = await db.scalar(
            select(SkillFile).where(SkillFile.skill_id == skill.id, SkillFile.relative_path == normalized)
        )
        if expected_file_id is not None and (existing is None or str(existing.id) != expected_file_id):
            raise ValidationError("skill_file_conflict")
        safe_filename = PurePosixPath(filename).name or PurePosixPath(normalized).name
        object_key = f"skills/{user_id}/{skill.id}/{uuid4().hex}/{safe_filename}"
        try:
            await self.storage.put(object_key, content, mime_type)
        except (BotoCoreError, ClientError, OSError, TimeoutError) as error:
            raise StorageUnavailableError("File storage is temporarily unavailable.") from error

        old_key = existing.object_key if existing is not None else None
        if existing is None:
            record = SkillFile(
                skill_id=skill.id,
                relative_path=normalized,
                object_key=object_key,
                filename=safe_filename,
                mime_type=mime_type,
                bytes=len(content),
                category=file_category(normalized, mime_type),
                is_executable=PurePosixPath(normalized).suffix.lower() in EXECUTABLE_SUFFIXES,
                author=user_id,
                is_binary=is_binary_mime(mime_type),
            )
            db.add(record)
        else:
            record = existing
            record.object_key = object_key
            record.filename = safe_filename
            record.mime_type = mime_type
            record.bytes = len(content)
            record.category = file_category(normalized, mime_type)
            record.is_executable = PurePosixPath(normalized).suffix.lower() in EXECUTABLE_SUFFIXES
            record.author = user_id
            record.is_binary = is_binary_mime(mime_type)
        try:
            await db.commit()
        except Exception:
            await db.rollback()
            try:
                await self.storage.delete(object_key)
            except Exception:
                pass
            raise
        if old_key:
            try:
                await self.storage.delete(old_key)
            except Exception:
                pass
        await db.refresh(record)
        return self._file_metadata(record)

    async def delete_file(self, skill_id: int, relative_path: str, user_id: int, db: AsyncSession) -> None:
        skill = await self._skill(skill_id, user_id, db)
        normalized = normalize_relative_path(relative_path)
        if normalized == "SKILL.md":
            raise ValidationError("SKILL.md cannot be deleted")
        file = await db.scalar(select(SkillFile).where(SkillFile.skill_id == skill.id, SkillFile.relative_path == normalized))
        if file is None:
            raise ResourceNotFoundError("Skill file not found")
        key = file.object_key
        await db.delete(file)
        await db.commit()
        try:
            await self.storage.delete(key)
        except Exception:
            pass

    @staticmethod
    def _virtual_skill_file(skill: Skill, version: SkillVersion) -> dict[str, object]:
        updated_at = version.updated_at or version.created_at
        file_id = f"skill-{skill.id}-version-{version.id}"
        return {
            "_id": file_id,
            "skillId": str(skill.id),
            "relativePath": "SKILL.md",
            "file_id": file_id,
            "filename": "SKILL.md",
            "filepath": "SKILL.md",
            "source": "database",
            "mimeType": "text/markdown",
            "bytes": len(version.content.encode("utf-8")),
            "category": "document",
            "isExecutable": False,
            "author": str(skill.created_by),
            "isBinary": False,
            "createdAt": version.created_at.isoformat(),
            "updatedAt": updated_at.isoformat(),
        }

    @staticmethod
    def _file_metadata(file: SkillFile) -> dict[str, object]:
        return {
            "_id": str(file.id),
            "skillId": str(file.skill_id),
            "relativePath": file.relative_path,
            "file_id": str(file.id),
            "filename": file.filename,
            "filepath": file.object_key,
            "storageKey": file.object_key,
            "source": "s3",
            "mimeType": file.mime_type,
            "bytes": file.bytes,
            "category": file.category,
            "isExecutable": file.is_executable,
            "author": str(file.author),
            "isBinary": file.is_binary,
            "createdAt": file.created_at.isoformat(),
            "updatedAt": (file.updated_at or file.created_at).isoformat(),
        }

    async def _skill(self, skill_id: int, user_id: int, db: AsyncSession) -> Skill:
        skill = await db.scalar(select(Skill).where(Skill.id == skill_id, Skill.created_by == user_id))
        if skill is None:
            raise ResourceNotFoundError("Skill not found")
        return skill

    async def _version(self, version_id: int, user_id: int, db: AsyncSession) -> SkillVersion:
        result = await db.execute(
            select(SkillVersion)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(SkillVersion.id == version_id, Skill.created_by == user_id)
        )
        version = result.scalar_one_or_none()
        if version is None:
            raise ResourceNotFoundError("Skill version not found")
        return version
