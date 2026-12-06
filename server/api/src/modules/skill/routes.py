"""The skill registry for a signed-in account.

Lists and reads are open to any caller who sees a binding of the skill; writes need an unscoped credential,
and what each write may touch is decided in ``policy``. File bytes come back as an attachment that browsers
neither sniff nor run.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import MAX_INTEGER_ID
from ..gateway.throttle import costly
from . import policy
from .packages import PackageCreate, PackagePreview, PackageSource, unpack
from .schemas import (
    DraftUpdate,
    ForkSkill,
    SkillBindingCreate,
    SkillBindingRead,
    SkillBindingUpdate,
    SkillCreate,
    SkillRead,
    SkillUpdate,
    SkillVersionContent,
    SkillVersionRead,
)
from .service import SkillService

SkillIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="Skill ID")]
BindingIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="Binding ID")]
VersionDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="Version number")]

router = APIRouter(prefix="/api/skills", tags=["Skills"])
service = SkillService()


@router.get("", response_model=list[SkillRead], summary="List the skills the caller can see")
async def list_skills(db: AsyncSessionDep, principal: CurrentPrincipalDep) -> list[SkillRead]:
    return await service.list_visible(principal.user_id, principal.is_superuser, db)


@router.post(
    "",
    response_model=SkillRead,
    status_code=status.HTTP_201_CREATED,
    summary="Define a skill with its first draft",
    responses={409: {"description": "That name is taken in the scope"}, 422: {"description": "Invalid skill package or scope"}},
)
async def create_skill(payload: SkillCreate, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> SkillRead:
    policy.require_unscoped(carries_a_scope(principal))

    return await service.create(payload, principal.user_id, principal.is_superuser, db)


@router.post("/import-preview", response_model=PackagePreview, dependencies=[Depends(costly)])
async def preview_package(body: PackageSource, principal: CurrentPrincipalDep) -> PackagePreview:
    policy.require_unscoped(carries_a_scope(principal))
    preview, _ = await unpack(body)
    return preview


@router.post("/import", response_model=SkillRead, status_code=201, dependencies=[Depends(costly)])
async def import_package(body: PackageCreate, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> SkillRead:
    policy.require_unscoped(carries_a_scope(principal))
    preview, files = await unpack(body)
    if preview.digest != body.digest:
        raise HTTPException(409, "The package has changed. Preview it again.")
    payload = SkillCreate(name=body.name, scope=body.scope, content=preview.content, files=files)
    return await service.create(
        payload, principal.user_id, principal.is_superuser, db, source="upload", source_ref=preview.digest
    )


@router.post("/{skill_id}/fork", response_model=SkillRead, status_code=201)
async def fork_skill(skill_id: SkillIdDep, body: ForkSkill, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> SkillRead:
    policy.require_unscoped(carries_a_scope(principal))
    return await service.fork(skill_id, body, principal.user_id, principal.is_superuser, db)


@router.get("/{skill_id}", response_model=SkillRead, summary="Read a skill")
async def get_skill(skill_id: SkillIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> SkillRead:
    return await service.get_visible(skill_id, principal.user_id, principal.is_superuser, db)


@router.patch("/{skill_id}", response_model=SkillRead, summary="Rename a skill")
async def rename_skill(
    skill_id: SkillIdDep, payload: SkillUpdate, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> SkillRead:
    policy.require_unscoped(carries_a_scope(principal))

    return await service.rename(skill_id, payload, principal.user_id, principal.is_superuser, db)


@router.delete("/{skill_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a skill")
async def delete_skill(skill_id: SkillIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> Response:
    policy.require_unscoped(carries_a_scope(principal))
    await service.remove(skill_id, principal.user_id, principal.is_superuser, db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{skill_id}/versions", response_model=list[SkillVersionRead], summary="List the versions")
async def list_versions(skill_id: SkillIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> list[SkillVersionRead]:
    return await service.list_versions(skill_id, principal.user_id, principal.is_superuser, db)


@router.post(
    "/{skill_id}/versions",
    response_model=SkillVersionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Open a new draft from the published version",
)
async def start_draft(skill_id: SkillIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> SkillVersionRead:
    policy.require_unscoped(carries_a_scope(principal))

    return await service.start_draft(skill_id, principal.user_id, principal.is_superuser, db)


@router.get("/{skill_id}/versions/{version}", response_model=SkillVersionContent, summary="Read a version")
async def get_version(
    skill_id: SkillIdDep, version: VersionDep, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> SkillVersionContent:
    return await service.get_version(skill_id, version, principal.user_id, principal.is_superuser, db)


@router.put("/{skill_id}/draft", response_model=SkillVersionRead, summary="Edit the draft")
async def edit_draft(
    skill_id: SkillIdDep, payload: DraftUpdate, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> SkillVersionRead:
    policy.require_unscoped(carries_a_scope(principal))

    return await service.edit_draft(skill_id, payload, principal.user_id, principal.is_superuser, db)


@router.post("/{skill_id}/publish", response_model=SkillVersionRead, summary="Publish the draft")
async def publish(skill_id: SkillIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> SkillVersionRead:
    policy.require_unscoped(carries_a_scope(principal))

    return await service.publish(skill_id, principal.user_id, principal.is_superuser, db)


@router.post("/{skill_id}/versions/{version}/rollback", response_model=SkillVersionRead, summary="Roll back to a version")
async def rollback(
    skill_id: SkillIdDep, version: VersionDep, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> SkillVersionRead:
    policy.require_unscoped(carries_a_scope(principal))

    return await service.rollback(skill_id, version, principal.user_id, principal.is_superuser, db)


@router.get("/{skill_id}/versions/{version}/files/{path:path}", summary="Download one file of a version")
async def download_file(
    skill_id: SkillIdDep, version: VersionDep, path: str, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> Response:
    found = await service.get_file(skill_id, version, path, principal.user_id, principal.is_superuser, db)

    return Response(
        content=found.content,
        media_type="application/octet-stream",
        headers={"X-Content-Type-Options": "nosniff", "Content-Disposition": 'attachment; filename="skill-file"'},
    )


@router.post("/{skill_id}/bindings", response_model=SkillRead, status_code=status.HTTP_201_CREATED, summary="Bind in a scope")
async def bind(
    skill_id: SkillIdDep, payload: SkillBindingCreate, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> SkillRead:
    policy.require_unscoped(carries_a_scope(principal))

    return await service.bind(skill_id, payload, principal.user_id, principal.is_superuser, db)


@router.patch("/bindings/{binding_id}", response_model=SkillBindingRead, summary="Switch a binding on or off")
async def switch_binding(
    binding_id: BindingIdDep, payload: SkillBindingUpdate, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> SkillBindingRead:
    policy.require_unscoped(carries_a_scope(principal))

    return await service.switch(binding_id, payload, principal.user_id, principal.is_superuser, db)


@router.delete("/bindings/{binding_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Take a skill out of a scope")
async def unbind(binding_id: BindingIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> Response:
    policy.require_unscoped(carries_a_scope(principal))
    await service.unbind(binding_id, principal.user_id, principal.is_superuser, db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
