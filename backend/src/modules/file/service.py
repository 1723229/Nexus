from pathlib import PurePath
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import get_settings
from ...infrastructure.object_storage import ObjectStorage
from ..common.exceptions import ResourceNotFoundError, StorageUnavailableError, ValidationError
from ..project.models import ProjectMember
from ..project.policy import can_manage_project
from ..project.service import ProjectService
from .models import FileAsset


class FileService:
    def __init__(
        self,
        storage: ObjectStorage,
        projects: ProjectService | None = None,
        max_size_bytes: int | None = None,
    ) -> None:
        self.storage = storage
        self.projects = projects or ProjectService()
        self.max_size_bytes = max_size_bytes or get_settings().MAX_UPLOAD_SIZE_BYTES

    async def create(
        self,
        project_id: int | None,
        user_id: int,
        filename: str,
        content_type: str,
        content: bytes,
        db: AsyncSession,
    ) -> FileAsset:
        if project_id is not None:
            await self.projects.get_for_user(project_id, user_id, db)
        if len(content) > self.max_size_bytes:
            raise ValidationError(f"File exceeds the {self.max_size_bytes} byte upload limit")
        safe_filename = PurePath(filename).name or "attachment"
        scope = f"projects/{project_id}" if project_id is not None else f"users/{user_id}"
        key = f"{scope}/{uuid4().hex}/{safe_filename}"
        try:
            await self.storage.put(key, content, content_type)
        except (BotoCoreError, ClientError, OSError, TimeoutError) as error:
            raise StorageUnavailableError("Object storage could not accept the file") from error
        asset = FileAsset(
            project_id=project_id,
            uploaded_by=user_id,
            object_key=key,
            filename=safe_filename,
            content_type=content_type,
            size_bytes=len(content),
        )
        db.add(asset)
        try:
            await db.commit()
        except Exception:
            await db.rollback()
            try:
                await self.storage.delete(key)
            except Exception:
                pass
            raise
        await db.refresh(asset)
        return asset

    async def get(self, file_id: int, user_id: int, db: AsyncSession) -> FileAsset:
        asset = await db.get(FileAsset, file_id)
        if asset is None:
            raise ResourceNotFoundError("File not found")
        if asset.project_id is None:
            if asset.uploaded_by != user_id:
                raise ResourceNotFoundError("File not found")
        else:
            await self.projects.get_for_user(asset.project_id, user_id, db)
        return asset

    async def list_for_user(self, user_id: int, db: AsyncSession) -> list[FileAsset]:
        result = await db.execute(
            select(FileAsset)
            .outerjoin(ProjectMember, ProjectMember.project_id == FileAsset.project_id)
            .where(or_(ProjectMember.user_id == user_id, FileAsset.uploaded_by == user_id))
            .order_by(FileAsset.id.desc())
        )
        return list(result.scalars().all())

    async def project_files(self, project_id: int, user_id: int, db: AsyncSession) -> list[FileAsset]:
        await self.projects.get_for_user(project_id, user_id, db)
        result = await db.execute(select(FileAsset).where(FileAsset.project_id == project_id).order_by(FileAsset.id.desc()))
        return list(result.scalars().all())

    async def available_project_files(self, project_id: int, user_id: int, db: AsyncSession) -> list[FileAsset]:
        await self.projects.get_for_user(project_id, user_id, db)
        assets = await self.list_for_user(user_id, db)
        return [asset for asset in assets if asset.project_id != project_id]

    async def attach_to_project(self, project_id: int, file_id: int, user_id: int, db: AsyncSession) -> FileAsset:
        await self.projects.get_for_user(project_id, user_id, db)
        asset = await self.get(file_id, user_id, db)
        asset.project_id = project_id
        await db.commit()
        await db.refresh(asset)
        return asset

    async def detach_from_project(self, project_id: int, file_id: int, user_id: int, db: AsyncSession) -> FileAsset:
        await self.projects.get_for_user(project_id, user_id, db)
        role = await self.projects.role_for_user(project_id, user_id, db)
        if not can_manage_project(role):
            raise ResourceNotFoundError("File not found")
        asset = await db.scalar(select(FileAsset).where(FileAsset.id == file_id, FileAsset.project_id == project_id))
        if asset is None:
            raise ResourceNotFoundError("File not found")
        asset.project_id = None
        await db.commit()
        await db.refresh(asset)
        return asset

    async def download_url(self, file_id: int, user_id: int, db: AsyncSession) -> str:
        asset = await self.get(file_id, user_id, db)
        try:
            return await self.storage.presigned_url(asset.object_key)
        except (BotoCoreError, ClientError, OSError, TimeoutError) as error:
            raise StorageUnavailableError("Object storage could not create a download URL") from error

    async def delete(self, file_id: int, user_id: int, db: AsyncSession) -> None:
        asset = await self.get(file_id, user_id, db)
        await db.delete(asset)
        await db.commit()
        try:
            await self.storage.delete(asset.object_key)
        except Exception:
            # Database ownership has already been removed. A later storage cleanup
            # job can safely retry the object deletion by key.
            pass
