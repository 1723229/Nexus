from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import JSONResponse

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.exceptions import ValidationError
from ..common.pagination import IntIdDep, ItemsPerPageDep, PageDep
from .dependencies import SkillServiceDep
from .schemas import (
    NativeSkillUpdate,
    SkillCreate,
    SkillEvaluationCreate,
    SkillEvaluationRead,
    SkillEvolutionCreate,
    SkillRead,
    SkillVersionRead,
)

router = APIRouter(tags=["Skills"])


def _native_skill(skill: Any, version: Any | None, file_count: int = 0) -> dict[str, Any]:
    created_at = skill.created_at
    updated_at = skill.updated_at or created_at
    if isinstance(created_at, datetime) and created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    if isinstance(updated_at, datetime) and updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)
    content = version.content if version is not None else ""
    version_number = version.version if version is not None else 1
    return {
        "_id": str(skill.id),
        "id": str(skill.id),
        "name": skill.name,
        "displayTitle": skill.name,
        "description": skill.description or "",
        "body": content,
        "frontmatter": {},
        "author": str(skill.created_by),
        "authorName": str(skill.created_by),
        "version": version_number,
        "source": "inline",
        "fileCount": file_count,
        "isPublic": False,
        "createdAt": created_at.isoformat() if isinstance(created_at, datetime) else None,
        "updatedAt": updated_at.isoformat() if isinstance(updated_at, datetime) else None,
    }


@router.get("/", response_model=list[SkillRead])
async def list_skills(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 100,
) -> list[SkillRead]:
    skills = await service.list_skills(principal.user_id, db)
    return [SkillRead.model_validate(skill, from_attributes=True) for skill in skills]


@router.get("", include_in_schema=False)
async def list_skills_native(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
    limit: int = 100,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Return the native client shape without relying on a trailing-slash redirect."""
    skills = await service.list_skills(principal.user_id, db)
    bounded_limit = max(1, min(limit, 100))
    offset = 0
    if cursor:
        try:
            offset = max(0, int(cursor))
        except ValueError as error:
            raise ValueError("cursor must be an integer") from error
    page = skills[offset : offset + bounded_limit]
    native: list[dict[str, Any]] = []
    for skill in page:
        version = await service.latest_version(skill.id, principal.user_id, db)
        native.append(_native_skill(skill, version, len(await service.list_files(skill.id, principal.user_id, db))))
    next_offset = offset + len(page)
    return {
        "skills": native,
        "has_more": next_offset < len(skills),
        "after": str(next_offset) if next_offset < len(skills) else None,
    }


@router.get("/{skill_id}")
async def get_skill(
    skill_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: SkillServiceDep
) -> dict[str, Any]:
    skill = await service.get(skill_id, principal.user_id, db)
    version = await service.latest_version(skill.id, principal.user_id, db)
    return _native_skill(skill, version, len(await service.list_files(skill.id, principal.user_id, db)))


async def _upload_skill_file(
    skill_id: int,
    relative_path: str,
    expected_file_id: str | None,
    upload: UploadFile,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> dict[str, object]:
    content = await upload.read(service.max_file_size + 1)
    return await service.upload_file(
        skill_id,
        relative_path,
        upload.filename or relative_path.rsplit("/", 1)[-1],
        upload.content_type or "application/octet-stream",
        content,
        principal.user_id,
        db,
        expected_file_id,
    )


@router.get("/{skill_id}/files")
async def list_skill_files(
    skill_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> dict[str, list[dict[str, object]]]:
    return {"files": await service.list_files(skill_id, principal.user_id, db)}


@router.post("/{skill_id}/files", status_code=201)
async def upload_skill_file(
    skill_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
    relative_path: str | None = Form(default=None, alias="relativePath"),
    relative_path_alias: str | None = Form(default=None, alias="relative_path"),
    expected_file_id: str | None = Form(default=None, alias="expectedFileId"),
    upload: UploadFile = File(..., alias="file"),
) -> dict[str, object]:
    path = relative_path or relative_path_alias or upload.filename
    if not path:
        raise ValidationError("relativePath is required")
    return await _upload_skill_file(skill_id, path, expected_file_id, upload, principal, db, service)


@router.post("/{skill_id}/files/{relative_path:path}", status_code=201)
async def replace_skill_file(
    skill_id: IntIdDep,
    relative_path: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
    expected_file_id: str | None = Form(default=None, alias="expectedFileId"),
    upload: UploadFile = File(..., alias="file"),
) -> dict[str, object]:
    return await _upload_skill_file(skill_id, relative_path, expected_file_id, upload, principal, db, service)


@router.get("/{skill_id}/files/{relative_path:path}")
async def get_skill_file(
    skill_id: IntIdDep,
    relative_path: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> dict[str, object]:
    metadata, content = await service.read_file(skill_id, relative_path, principal.user_id, db)
    result = dict(metadata)
    result["relativePath"] = metadata["relativePath"]
    result["content"] = None if metadata["isBinary"] else content.decode("utf-8", errors="replace")
    result["bytes"] = len(content)
    return result


@router.delete("/{skill_id}/files/{relative_path:path}")
async def delete_skill_file(
    skill_id: IntIdDep,
    relative_path: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> dict[str, object]:
    await service.delete_file(skill_id, relative_path, principal.user_id, db)
    return {"skillId": str(skill_id), "relativePath": relative_path, "deleted": True}


@router.post("", include_in_schema=False, status_code=201)
@router.post("/", status_code=201)
async def create_skill(
    values: SkillCreate, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: SkillServiceDep
) -> dict[str, Any]:
    skill, version = await service.create(values, principal.user_id, db)
    return _native_skill(skill, version)


@router.patch("/{skill_id}", response_model=None)
async def update_skill(
    skill_id: IntIdDep,
    values: NativeSkillUpdate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> dict[str, Any] | JSONResponse:
    try:
        skill, version = await service.update_native(skill_id, values, principal.user_id, db)
    except ValidationError as error:
        if str(error) == "skill_version_conflict":
            current = await service.get(skill_id, principal.user_id, db)
            current_version = await service.latest_version(skill_id, principal.user_id, db)
            return JSONResponse(
                status_code=409,
                content={"error": "skill_version_conflict", "current": _native_skill(current, current_version)},
            )
        raise
    return _native_skill(skill, version)


@router.delete("/{skill_id}")
async def delete_skill(
    skill_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> dict[str, Any]:
    await service.delete(skill_id, principal.user_id, db)
    return {"id": str(skill_id), "deleted": True, "cleanupComplete": True}


@router.get("/{skill_id}/versions", response_model=list[SkillVersionRead])
async def list_versions(
    skill_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: SkillServiceDep
) -> list[SkillVersionRead]:
    versions = await service.versions(skill_id, principal.user_id, db)
    return [SkillVersionRead.model_validate(version, from_attributes=True) for version in versions]


@router.post("/versions/{version_id}/evaluate", status_code=201)
async def evaluate_skill(
    version_id: IntIdDep,
    values: SkillEvaluationCreate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> dict[str, int]:
    evaluation = await service.evaluate(version_id, values, principal.user_id, db)
    return {"id": evaluation.id, "score": evaluation.score}


@router.get("/versions/{version_id}/evaluations", response_model=list[SkillEvaluationRead])
async def list_evaluations(
    version_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> list[SkillEvaluationRead]:
    evaluations = await service.evaluations(version_id, principal.user_id, db)
    return [SkillEvaluationRead.model_validate(item, from_attributes=True) for item in evaluations]


@router.post("/versions/{version_id}/publish", response_model=SkillVersionRead)
async def publish_skill(
    version_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: SkillServiceDep
) -> SkillVersionRead:
    version = await service.publish(version_id, principal.user_id, db)
    return SkillVersionRead.model_validate(version, from_attributes=True)


@router.post("/versions/{version_id}/evolve", response_model=SkillVersionRead, status_code=201)
async def evolve_skill(
    version_id: IntIdDep,
    values: SkillEvolutionCreate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> SkillVersionRead:
    version = await service.evolve(version_id, values, principal.user_id, db)
    return SkillVersionRead.model_validate(version, from_attributes=True)


@router.post("/versions/{version_id}/archive", response_model=SkillVersionRead)
async def archive_skill(
    version_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: SkillServiceDep,
) -> SkillVersionRead:
    version = await service.archive(version_id, principal.user_id, db)
    return SkillVersionRead.model_validate(version, from_attributes=True)
