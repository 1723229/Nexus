from fastapi import APIRouter

from ...infrastructure.auth.deps import CurrentPrincipalDep, CurrentUserDep
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import IntIdDep
from .dependencies import MarketServiceDep
from .schemas import MarketAssetRead

router = APIRouter(tags=["Market"])


@router.get("/assets", response_model=list[MarketAssetRead])
async def list_assets(db: AsyncSessionDep, _: CurrentUserDep, service: MarketServiceDep) -> list[MarketAssetRead]:
    assets = await service.list_assets(db)
    return [MarketAssetRead.model_validate(asset, from_attributes=True) for asset in assets]


@router.post("/assets/{asset_id}/install")
async def install_asset(
    asset_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: MarketServiceDep,
) -> dict[str, int | str]:
    return await service.install(asset_id, principal.user_id, db)
