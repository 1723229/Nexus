from datetime import datetime

from pydantic import BaseModel, ConfigDict


class FileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    project_id: int | None
    uploaded_by: int
    object_key: str
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


class FileDownload(BaseModel):
    url: str
