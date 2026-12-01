from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Query
from sqlalchemy import desc, func, select

from ....infrastructure.auth.deps import CurrentPrincipalDep
from ....infrastructure.dependencies import AsyncSessionDep
from ....infrastructure.object_storage import get_object_storage
from ....modules.common.exceptions import ValidationError
from ....modules.common.pagination import MAX_INTEGER_ID, IntIdDep
from ....modules.conversation.models import Conversation
from ....modules.conversation.service import ConversationService
from ....modules.file.dependencies import FileServiceDep
from ....modules.file.service import FileService
from ....modules.project.models import Project
from ....modules.project.schemas import ProjectCreate, ProjectUpdate
from ....modules.project.service import ProjectService
from ....modules.team.models import Team, TeamMember
from ....modules.team.policy import TeamRole
from ....modules.team.schemas import TeamCreate
from ....modules.team.service import TeamService
from .common import project_payload

router = APIRouter()
MIN_DATETIME = datetime.min.replace(tzinfo=UTC)


def _numeric_id(value: str | int, field: str) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as error:
        raise ValidationError(f"{field} must be an integer") from error
    if parsed < 1 or parsed > MAX_INTEGER_ID:
        raise ValidationError(f"{field} must be a positive 32-bit integer")
    return parsed


def _file_payload(asset: Any) -> dict[str, Any]:
    return {
        "file_id": str(asset.id),
        "filename": asset.filename,
        "type": asset.content_type,
        "bytes": asset.size_bytes,
        "availability": "ready",
    }


async def _project_payload(
    project: Project,
    user_id: int,
    db: AsyncSessionDep,
    file_service: FileService,
) -> dict[str, Any]:
    conversation_count = int(
        await db.scalar(select(func.count(Conversation.id)).where(Conversation.project_id == project.id)) or 0
    )
    last_conversation = await db.scalar(
        select(Conversation).where(Conversation.project_id == project.id).order_by(desc(Conversation.updated_at)).limit(1)
    )
    files = await file_service.project_files(project.id, user_id, db)
    return project_payload(
        project,
        conversation_count=conversation_count,
        last_conversation_at=last_conversation.updated_at if last_conversation else None,
        last_conversation_id=last_conversation.id if last_conversation else None,
        file_count=len(files),
        file_ids=[str(asset.id) for asset in files],
    )


def _file_service() -> FileService:
    return FileService(get_object_storage())


@router.get("/projects")
async def list_compat_projects(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    sort_by: str = Query(default="lastConversationAt", alias="sortBy"),
    sort_direction: str = Query(default="desc", alias="sortDirection"),
    search: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return the project response consumed by the unmodified chat client."""
    if sort_by not in {"name", "createdAt", "lastConversationAt"}:
        raise ValidationError("sortBy is invalid")
    if sort_direction not in {"asc", "desc"}:
        raise ValidationError("sortDirection is invalid")
    projects = await ProjectService().list_for_user(principal.user_id, db)
    if search:
        needle = search.casefold()
        projects = [
            project
            for project in projects
            if needle in project.name.casefold()
            or needle in (project.description or "").casefold()
            or needle in (project.instructions or "").casefold()
        ]

    enriched: list[tuple[Project, int, datetime | None, int]] = []
    for project in projects:
        conversation_count = int(
            await db.scalar(select(func.count(Conversation.id)).where(Conversation.project_id == project.id)) or 0
        )
        last_conversation = await db.scalar(
            select(Conversation).where(Conversation.project_id == project.id).order_by(desc(Conversation.updated_at)).limit(1)
        )
        enriched.append(
            (
                project,
                conversation_count,
                last_conversation.updated_at if last_conversation else None,
                last_conversation.id if last_conversation else 0,
            )
        )

    reverse = sort_direction == "desc"
    if sort_by == "name":
        enriched.sort(key=lambda item: item[0].name.casefold(), reverse=reverse)
    elif sort_by == "createdAt":
        enriched.sort(key=lambda item: item[0].created_at, reverse=reverse)
    else:
        enriched.sort(key=lambda item: item[2] or item[0].updated_at or MIN_DATETIME, reverse=reverse)

    offset = 0
    if cursor:
        try:
            offset = int(cursor)
        except ValueError as error:
            raise ValidationError("cursor must be an integer") from error
        if offset < 0:
            raise ValidationError("cursor must be non-negative")

    page = enriched[offset : offset + limit]
    service = _file_service()
    payloads = [await _project_payload(project, principal.user_id, db, service) for project, _, _, _ in page]
    next_offset = offset + len(page)
    return {"projects": payloads, "nextCursor": str(next_offset) if next_offset < len(enriched) else None}


@router.post("/projects", status_code=201)
async def create_compat_project(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("name is required")
    description = body.get("description")
    instructions = body.get("instructions")
    if description is not None and not isinstance(description, str):
        raise ValidationError("description must be a string")
    if instructions is not None and not isinstance(instructions, str):
        raise ValidationError("instructions must be a string")

    team_id = body.get("team_id")
    if team_id is None:
        team_id = await db.scalar(
            select(TeamMember.team_id)
            .join(Team, Team.id == TeamMember.team_id)
            .where(
                TeamMember.user_id == principal.user_id,
                TeamMember.role.in_([TeamRole.OWNER.value, TeamRole.ADMIN.value]),
            )
            .order_by(TeamMember.team_id)
        )
        if team_id is None:
            team = await TeamService().create(
                TeamCreate(name=f"Personal workspace {principal.user_id}", description=None),
                principal.user_id,
                db,
            )
            team_id = team.id
    project = await ProjectService().create(
        ProjectCreate(
            team_id=_numeric_id(team_id, "team_id"),
            name=name.strip(),
            description=description.strip() if isinstance(description, str) else None,
        ),
        principal.user_id,
        db,
    )
    if isinstance(instructions, str):
        project.instructions = instructions
        await db.commit()
        await db.refresh(project)
    return await _project_payload(project, principal.user_id, db, _file_service())


@router.get("/projects/{project_id}")
async def get_compat_project(
    project_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
) -> dict[str, Any]:
    project = await ProjectService().get_for_user(_numeric_id(project_id, "projectId"), principal.user_id, db)
    return await _project_payload(project, principal.user_id, db, _file_service())


@router.patch("/projects/{project_id}")
async def update_compat_project(
    project_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    if "name" in body and (not isinstance(body["name"], str) or not body["name"].strip()):
        raise ValidationError("name is required")
    if "description" in body and body["description"] is not None and not isinstance(body["description"], str):
        raise ValidationError("description must be a string")
    if "instructions" in body and body["instructions"] is not None and not isinstance(body["instructions"], str):
        raise ValidationError("instructions must be a string")
    try:
        update_values: dict[str, Any] = {}
        if "name" in body:
            update_values["name"] = body["name"].strip()
        if "description" in body:
            update_values["description"] = body["description"]
        if "instructions" in body:
            update_values["instructions"] = body["instructions"]
        if "contextRevision" in body:
            update_values["context_revision"] = body["contextRevision"]
        values = ProjectUpdate(**update_values)
    except (TypeError, ValueError) as error:
        raise ValidationError("Invalid project update") from error
    project = await ProjectService().update_for_user(_numeric_id(project_id, "projectId"), values, principal.user_id, db)
    return await _project_payload(project, principal.user_id, db, _file_service())


@router.delete("/projects/{project_id}")
async def delete_compat_project(
    project_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
) -> dict[str, int]:
    await ProjectService().delete_for_user(_numeric_id(project_id, "projectId"), principal.user_id, db)
    return {"deletedCount": 1, "modifiedCount": 0}


@router.put("/projects/conversations/{conversation_id}")
async def assign_conversation_to_project(
    conversation_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    conversation = await ConversationService().get_for_user(
        _numeric_id(conversation_id, "conversationId"), principal.user_id, db
    )
    target = body.get("projectId")
    if target is None:
        raise ValidationError("projectId must be a project id")
    target_project = await ProjectService().get_for_user(_numeric_id(target, "projectId"), principal.user_id, db)
    previous_project_id = conversation.project_id
    conversation.project_id = target_project.id
    await db.commit()
    await db.refresh(conversation)
    return {
        "conversation": {
            "conversationId": str(conversation.id),
            "chatProjectId": str(conversation.project_id),
            "projectId": conversation.project_id,
            "title": conversation.title,
        },
        "previousProjectId": str(previous_project_id) if previous_project_id is not None else None,
        "projectId": str(conversation.project_id),
    }


@router.get("/projects/{project_id}/files")
async def list_project_files(
    project_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
) -> list[dict[str, Any]]:
    assets = await service.project_files(_numeric_id(project_id, "projectId"), principal.user_id, db)
    return [_file_payload(asset) for asset in assets]


@router.get("/projects/{project_id}/files/available")
async def list_available_project_files(
    project_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    search: str | None = Query(default=None),
) -> dict[str, Any]:
    assets = await service.available_project_files(_numeric_id(project_id, "projectId"), principal.user_id, db)
    if search:
        needle = search.casefold()
        assets = [asset for asset in assets if needle in asset.filename.casefold()]
    offset = 0
    if cursor:
        try:
            offset = int(cursor)
        except ValueError as error:
            raise ValidationError("cursor must be an integer") from error
        if offset < 0:
            raise ValidationError("cursor must be non-negative")
    page = assets[offset : offset + limit]
    next_offset = offset + len(page)
    return {
        "files": [_file_payload(asset) for asset in page],
        "nextCursor": str(next_offset) if next_offset < len(assets) else None,
    }


@router.post("/projects/{project_id}/files")
async def add_project_file(
    project_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    file_id = body.get("file_id")
    if file_id is None:
        raise ValidationError("file_id is required")
    target_id = _numeric_id(project_id, "projectId")
    await service.attach_to_project(target_id, _numeric_id(file_id, "file_id"), principal.user_id, db)
    project = await ProjectService().get_for_user(target_id, principal.user_id, db)
    return await _project_payload(project, principal.user_id, db, service)


@router.delete("/projects/{project_id}/files/{file_id}")
async def remove_project_file(
    project_id: str,
    file_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: FileServiceDep,
) -> dict[str, Any]:
    target_id = _numeric_id(project_id, "projectId")
    await service.detach_from_project(target_id, _numeric_id(file_id, "file_id"), principal.user_id, db)
    project = await ProjectService().get_for_user(target_id, principal.user_id, db)
    return await _project_payload(project, principal.user_id, db, service)
