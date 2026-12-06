"""Resource versions explicitly selected for a new chat."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from .exceptions import ValidationError


class ResourcePin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resource_id: Annotated[int, Field(gt=0)]
    version_id: Annotated[int, Field(gt=0)]


class InvalidResourceSelection(ValidationError):
    public_detail = "A selected resource version is unavailable, duplicated or inaccessible. Refresh the selection."
