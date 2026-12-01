import json
from typing import Any

from fastapi import APIRouter, Body, File, Form, UploadFile
from fastapi.responses import Response
from sqlalchemy import select

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.dependencies import AsyncSessionDep
from ..agent.models import AgentDefinition, AgentVersion
from ..common.exceptions import ResourceNotFoundError, StorageUnavailableError
from ..common.pagination import MAX_INTEGER_ID, IntIdDep, ItemsPerPageDep, PageDep
from .dependencies import FileServiceDep
from .models import FileAsset
from .schemas import FileDownload, FileRead

router = APIRouter(tags=["Files"])


def _native_file(asset: Any, *, temp_file_id: str | None = None, conversation_id: str | None = None) -> dict[str, Any]:
    file_id = str(asset.id)
    return {
        "_id": file_id,
        "id": file_id,
        "user": str(asset.uploaded_by),
        "conversationId": conversation_id,
        "file_id": file_id,
        "temp_file_id": temp_file_id or file_id,
        "bytes": asset.size_bytes,
        "embedded": False,
        "filename": asset.filename,
        "filepath": asset.object_key,
        "object": "file",
        "type": asset.content_type,
        "usage": 1,
        "createdAt": asset.created_at.isoformat() if asset.created_at else None,
        "updatedAt": asset.updated_at.isoformat() if asset.updated_at else None,
    }


@router.get("/")
async def list_files(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 100,
) -> list[dict[str, Any]]:
    assets = await service.list_for_user(principal.user_id, db)
    return [_native_file(asset) for asset in assets]


@router.get("", include_in_schema=False)
async def list_files_without_trailing_slash(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 100,
) -> list[dict[str, Any]]:
    return await list_files(principal, db, service, page, items_per_page)


@router.post("/", status_code=201)
@router.post("", status_code=201, include_in_schema=False)
@router.post("/images", status_code=201)
async def upload_file(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
    project_id: int | None = Form(default=None, ge=1, le=MAX_INTEGER_ID, alias="project_id"),
    project_id_alias: int | None = Form(default=None, ge=1, le=MAX_INTEGER_ID, alias="projectId"),
    conversation_id: str | None = Form(default=None, alias="conversationId"),
    file_id: str | None = Form(default=None),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    project_id = project_id if project_id is not None else project_id_alias
    content = await file.read(service.max_size_bytes + 1)
    asset = await service.create(
        project_id,
        principal.user_id,
        file.filename or "attachment",
        file.content_type or "application/octet-stream",
        content,
        db,
    )
    return _native_file(asset, temp_file_id=file_id, conversation_id=conversation_id)


@router.post("/usage")
async def mark_file_usage(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, int]:
    """Touch owner-visible uploads while they remain in a composer queue.

    The current storage model has no expiry column.  Resolving each id through
    the normal ownership check still gives the client a stable, truthful
    acknowledgement and keeps this endpoint ready for a future retention job.
    """
    raw_ids = body.get("file_ids", [])
    if not isinstance(raw_ids, list):
        raise ResourceNotFoundError("file_ids must be a list")
    held = 0
    for raw_id in raw_ids[:100]:
        try:
            file_id = int(str(raw_id))
        except (TypeError, ValueError):
            continue
        try:
            await service.get(file_id, principal.user_id, db)
        except ResourceNotFoundError:
            continue
        held += 1
    return {"held": held}


@router.get("/{file_id}/preview")
async def preview_file(
    file_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
) -> dict[str, Any]:
    """Return a bounded inline preview for text-like attachments."""
    asset = await service.get(file_id, principal.user_id, db)
    try:
        content = await service.storage.get(asset.object_key)
    except Exception as error:
        raise StorageUnavailableError("Object storage could not read the file") from error
    result: dict[str, Any] = {"file_id": str(file_id), "status": "ready"}
    if asset.content_type.startswith("text/") or asset.content_type in {
        "application/json",
        "application/xml",
        "application/javascript",
    }:
        result["text"] = content[:256_000].decode("utf-8", errors="replace")
        result["textFormat"] = "text"
    return result


@router.get("/download-url/{user_id}/{file_id}")
async def download_file_url(
    user_id: str, file_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: FileServiceDep
) -> dict[str, Any]:
    if user_id != str(principal.user_id):
        raise ResourceNotFoundError("File not found")
    asset = await service.get(file_id, principal.user_id, db)
    return {
        "url": await service.download_url(file_id, principal.user_id, db),
        "filename": asset.filename,
        "type": asset.content_type,
        "metadata": _native_file(asset),
    }


@router.get("/agent/{agent_id}")
async def list_agent_files(
    agent_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
) -> list[dict[str, Any]]:
    """Return files attached to an owned agent in the native client shape."""
    raw_id = agent_id.removeprefix("agent_")
    if not raw_id.isdigit():
        raise ResourceNotFoundError("Agent not found")
    agent = await db.scalar(
        select(AgentDefinition).where(
            AgentDefinition.id == int(raw_id),
            AgentDefinition.created_by == principal.user_id,
        )
    )
    if agent is None:
        raise ResourceNotFoundError("Agent not found")
    version = await db.scalar(
        select(AgentVersion)
        .where(AgentVersion.agent_id == agent.id, AgentVersion.published.is_(True))
        .order_by(AgentVersion.version.desc())
    )
    if version is None:
        return []
    try:
        config = json.loads(version.config_json)
    except json.JSONDecodeError:
        return []
    file_ids = config.get("file_ids", []) if isinstance(config, dict) else []
    if not isinstance(file_ids, list):
        return []
    files: list[dict[str, Any]] = []
    for raw_id in file_ids[:100]:
        try:
            asset = await db.get(FileAsset, int(str(raw_id)))
        except (TypeError, ValueError):
            continue
        if asset is not None and (asset.uploaded_by == principal.user_id or asset.project_id is not None):
            files.append(_native_file(asset))
    return files


@router.get("/download/{user_id}/{file_id}")
async def download_file_content(
    user_id: str, file_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: FileServiceDep
) -> Response:
    if user_id != str(principal.user_id):
        raise ResourceNotFoundError("File not found")
    asset = await service.get(file_id, principal.user_id, db)
    try:
        content = await service.storage.get(asset.object_key)
    except Exception as error:
        raise StorageUnavailableError("Object storage could not read the file") from error
    return Response(
        content=content,
        media_type=asset.content_type,
        headers={"Content-Disposition": f'attachment; filename="{asset.filename}"'},
    )


@router.get("/{file_id}", response_model=FileRead)
async def get_file(
    file_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: FileServiceDep
) -> FileRead:
    return FileRead.model_validate(await service.get(file_id, principal.user_id, db), from_attributes=True)


@router.delete("/")
async def delete_files(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    requested = body.get("files")
    if not isinstance(requested, list):
        return {"message": "Nothing provided to delete", "deletedFileIds": [], "failedFileIds": []}
    deleted: list[str] = []
    failed: list[str] = []
    for item in requested:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("file_id")
        try:
            file_id = int(str(raw_id))
        except (TypeError, ValueError):
            failed.append(str(raw_id or ""))
            continue
        try:
            await service.delete(file_id, principal.user_id, db)
        except Exception:
            failed.append(str(raw_id))
        else:
            deleted.append(str(file_id))
    return {"message": "Files deleted", "deletedFileIds": deleted, "failedFileIds": failed}


@router.get("/{file_id}/download", response_model=FileDownload)
async def download_file(
    file_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
) -> FileDownload:
    return FileDownload(url=await service.download_url(file_id, principal.user_id, db))


@router.delete("/{file_id}", status_code=204)
async def delete_file(
    file_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
) -> None:
    await service.delete(file_id, principal.user_id, db)
