"""Model endpoint request and response schemas.

The key goes in on create and update and never comes out: a response carries ``api_key_masked``.
"""

from datetime import datetime
from typing import Annotated, ClassVar, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from ..common.schemas import EncodableText, PartialUpdate, not_nullable_columns
from .models import ModelEndpoint

AgentKind = Literal["claude-code", "codex"]
BASE_URL_MAX = 300
KEY_MAX = 4096
MODEL_NAME_MAX = 200
MODELS_MAX = 100

Name = Annotated[str, Field(description="Name of the endpoint", min_length=1, max_length=100)]
BaseUrl = Annotated[str, Field(description="Where requests go; empty for the vendor's own", max_length=BASE_URL_MAX)]
DefaultModel = Annotated[str | None, Field(description="Model used unless told another", max_length=MODEL_NAME_MAX)]
ModelName = Annotated[str, Field(min_length=1, max_length=MODEL_NAME_MAX)]
Models = Annotated[list[ModelName], Field(description="Models offered in the picker", max_length=MODELS_MAX)]


def _plain_http_url(value: str) -> str:
    """The address, or empty for the vendor's own; refused unless http or https with no credentials."""
    if not value:
        return value

    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("must be an http or https URL without credentials")
    if parts.port is not None and parts.port < 1:
        raise ValueError("has a port that is not one")

    return value


class ModelEndpointCreate(EncodableText):
    """Schema for adding an endpoint and the key to use with it."""

    agent_kind: Annotated[AgentKind, Field(description="claude-code or codex")]
    name: Name
    api_key: Annotated[
        str, Field(description="The key; kept sealed, never returned", min_length=1, max_length=KEY_MAX, repr=False)
    ]
    base_url: BaseUrl = ""
    default_model: DefaultModel = None
    models: Models = Field(default_factory=list)
    enabled: bool = True
    is_default: bool = False

    @field_validator("base_url")
    @classmethod
    def _http(cls, value: str) -> str:
        return _plain_http_url(value)


class ModelEndpointRead(BaseModel):
    """An endpoint as the administrator sees it: the key only masked."""

    id: int
    agent_kind: str
    name: str
    base_url: str
    api_key_masked: str
    default_model: str | None = None
    models: list[str]
    enabled: bool
    is_default: bool
    created_by: int
    created_at: datetime
    updated_at: datetime | None = None


class ModelEndpointUpdate(EncodableText, PartialUpdate):
    """Schema for changing an endpoint: omit a field to keep it; a key starting with the mask is kept too."""

    NOT_NULLABLE: ClassVar[tuple[str, ...]] = (*not_nullable_columns(ModelEndpoint), "api_key")

    name: Annotated[str | None, Field(description="Name of the endpoint", min_length=1, max_length=100)] = None
    base_url: Annotated[str | None, Field(description="Where requests go", max_length=BASE_URL_MAX)] = None
    api_key: Annotated[str | None, Field(description="A new key", min_length=1, max_length=KEY_MAX, repr=False)] = None
    default_model: DefaultModel = None
    models: Annotated[list[ModelName] | None, Field(max_length=MODELS_MAX)] = None
    enabled: bool | None = None
    is_default: bool | None = None

    @field_validator("base_url")
    @classmethod
    def _http(cls, value: str | None) -> str | None:
        return None if value is None else _plain_http_url(value)
