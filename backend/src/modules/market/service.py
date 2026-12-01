from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..common.exceptions import ResourceExistsError, ResourceNotFoundError
from .models import MarketAsset, MarketInstall


class MarketService:
    async def list_assets(self, db: AsyncSession) -> list[MarketAsset]:
        result = await db.execute(select(MarketAsset).where(MarketAsset.published.is_(True)).order_by(MarketAsset.id))
        return list(result.scalars().all())

    async def install(self, asset_id: int, user_id: int, db: AsyncSession) -> dict[str, int | str]:
        asset = await db.scalar(select(MarketAsset).where(MarketAsset.id == asset_id, MarketAsset.published.is_(True)))
        if asset is None:
            raise ResourceNotFoundError("Market asset not found")
        db.add(MarketInstall(asset_id=asset_id, user_id=user_id))
        try:
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ResourceExistsError("Asset is already installed") from error
        return {"asset_id": asset_id, "version": asset.version}
