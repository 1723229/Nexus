from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ..common.schemas import EncodableText


class MCPTransport(StrEnum):
    STDIO = "stdio"
    HTTP = "http"
    SSE = "sse"


class MCPServerCreate(EncodableText):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    transport: MCPTransport
    endpoint: Annotated[str, Field(min_length=1, max_length=500)]
    config: dict[str, object] = Field(default_factory=dict)


class MCPServerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_by: int
    name: str
    transport: str
    endpoint: str
    config: dict[str, object]
    enabled: bool
    created_at: datetime


class MCPBindingCreate(EncodableText):
    project_id: Annotated[int, Field(ge=1)]
    server_id: Annotated[int, Field(ge=1)]


class MCPBindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    project_id: int
    server_id: int
    created_by: int
    created_at: datetime


class MCPToolCall(EncodableText):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    arguments: dict[str, object] = Field(default_factory=dict)
    project_id: int | None = Field(default=None, ge=1)
