from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ..common.schemas import EncodableText


class AgentCreate(EncodableText):
    model_config = ConfigDict(extra="allow")

    name: Annotated[str, Field(min_length=1, max_length=120)]
    description: Annotated[str | None, Field(default=None, max_length=5000)]
    provider: Annotated[str, Field(min_length=1, max_length=80)]
    config: dict[str, object] = Field(default_factory=dict)


class AgentUpdate(EncodableText):
    model_config = ConfigDict(extra="allow")

    name: Annotated[str | None, Field(default=None, min_length=1, max_length=120)]
    description: Annotated[str | None, Field(default=None, max_length=5000)]
    provider: Annotated[str | None, Field(default=None, min_length=1, max_length=80)]
    config: dict[str, object] | None = None


class AgentVersionCreate(EncodableText):
    config: dict[str, object] = Field(default_factory=dict)


class AgentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_by: int
    name: str
    description: str | None
    provider: str
    created_at: datetime
    updated_at: datetime


class AgentVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    agent_id: int
    version: int
    config: dict[str, object]
    published: bool
    created_at: datetime


class ProviderCredentialCreate(EncodableText):
    provider: Annotated[str, Field(min_length=1, max_length=80)]
    label: Annotated[str, Field(min_length=1, max_length=120)]
    token: Annotated[str, Field(min_length=1, max_length=5000)]
    env_var: Annotated[str | None, Field(default=None, max_length=120)]


class ProviderCredentialUpdate(EncodableText):
    provider: Annotated[str, Field(min_length=1, max_length=80)]
    label: Annotated[str, Field(min_length=1, max_length=120)] = "default"
    token: Annotated[str, Field(min_length=1, max_length=5000)]
    env_var: Annotated[str | None, Field(default=None, max_length=120)]


class ProviderCredentialRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: str
    label: str
    env_var: str
    created_at: datetime
