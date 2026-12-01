from datetime import datetime

from pydantic import BaseModel, ConfigDict


class MarketAssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    kind: str
    version: str
    description: str | None
    source_url: str
    published: bool
    created_at: datetime
