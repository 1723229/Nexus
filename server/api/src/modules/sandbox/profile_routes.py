"""The sandbox profiles: what any account may pick from, and what administrators manage."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response, status

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.config.settings import settings
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import MAX_INTEGER_ID
from ..gateway.throttle import costly
from .exceptions import SandboxProfileAdminOnlyError, ScopedCredentialCannotWriteSandboxProfileError
from .profile_schemas import SandboxProfileCreate, SandboxProfileRead, SandboxProfileSummary, SandboxProfileUpdate
from .profile_service import SandboxProfileService

ProfileIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="Sandbox profile ID")]

router = APIRouter(prefix="/api/sandbox-profiles", tags=["Sandbox profiles"])
service = SandboxProfileService()


async def _writer(principal: CurrentPrincipalDep) -> CurrentPrincipalDep:
    """The caller of a write: refused when the credential carries a scope."""
    if carries_a_scope(principal):
        raise ScopedCredentialCannotWriteSandboxProfileError()

    return principal


WriterDep = Annotated[CurrentPrincipalDep, Depends(_writer)]


@router.get(
    "",
    response_model=list[SandboxProfileRead] | list[SandboxProfileSummary],
    summary="List the sandbox profiles (all of them for an administrator, the built ones for anyone else)",
)
async def list_profiles(
    db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> list[SandboxProfileRead] | list[SandboxProfileSummary]:
    return await service.list(db, is_superuser=principal.is_superuser)


@router.post("", response_model=SandboxProfileRead, status_code=status.HTTP_201_CREATED, summary="Add a profile")
async def create_profile(payload: SandboxProfileCreate, db: AsyncSessionDep, principal: WriterDep) -> SandboxProfileRead:
    return await service.create(
        db, payload, principal.user_id, is_superuser=principal.is_superuser, base_image=settings.SANDBOX_IMAGE
    )


@router.get("/build-defaults", summary="Defaults for the administrator's sandbox editor")
async def build_defaults(principal: CurrentPrincipalDep) -> dict[str, str]:
    if not principal.is_superuser:
        raise SandboxProfileAdminOnlyError()
    return {"dockerfile": f"FROM {settings.SANDBOX_IMAGE}\n"}


@router.get("/{profile_id}", response_model=SandboxProfileRead, summary="One profile, with its Dockerfile and build log")
async def get_profile(profile_id: ProfileIdDep, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> SandboxProfileRead:
    return await service.get(db, profile_id, is_superuser=principal.is_superuser)


@router.patch("/{profile_id}", response_model=SandboxProfileRead, summary="Change a profile")
async def update_profile(
    profile_id: ProfileIdDep, payload: SandboxProfileUpdate, db: AsyncSessionDep, principal: WriterDep
) -> SandboxProfileRead:
    return await service.change(db, profile_id, payload, is_superuser=principal.is_superuser, base_image=settings.SANDBOX_IMAGE)


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a profile")
async def delete_profile(profile_id: ProfileIdDep, db: AsyncSessionDep, principal: WriterDep) -> Response:
    await service.remove(db, profile_id, is_superuser=principal.is_superuser)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{profile_id}/build",
    response_model=SandboxProfileRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Build the profile's image; answers at once, and the status says how it went",
    dependencies=[Depends(costly)],
)
async def build_profile(profile_id: ProfileIdDep, db: AsyncSessionDep, principal: WriterDep) -> SandboxProfileRead:
    return await service.start_build(db, profile_id, is_superuser=principal.is_superuser, base_image=settings.SANDBOX_IMAGE)
