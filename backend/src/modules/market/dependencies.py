from typing import Annotated

from fastapi import Depends

from .service import MarketService


def get_market_service() -> MarketService:
    return MarketService()


MarketServiceDep = Annotated[MarketService, Depends(get_market_service)]
