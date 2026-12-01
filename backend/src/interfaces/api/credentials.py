"""Provider credential endpoints used by the web settings screens."""

from fastapi import APIRouter

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.dependencies import AsyncSessionDep
from ...modules.agent.dependencies import AgentServiceDep
from ...modules.agent.schemas import ProviderCredentialRead, ProviderCredentialUpdate

router = APIRouter(tags=["Provider credentials"])


@router.get("/keys", response_model=list[ProviderCredentialRead])
async def list_keys(
    principal: CurrentPrincipalDep, db: AsyncSessionDep, service: AgentServiceDep
) -> list[ProviderCredentialRead]:
    credentials = await service.credentials(principal.user_id, db)
    return [ProviderCredentialRead.model_validate(item, from_attributes=True) for item in credentials]


@router.put("/keys", response_model=ProviderCredentialRead)
async def save_key(
    values: ProviderCredentialUpdate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: AgentServiceDep,
) -> ProviderCredentialRead:
    credential = await service.upsert_credential(values, principal.user_id, db)
    return ProviderCredentialRead.model_validate(credential, from_attributes=True)
