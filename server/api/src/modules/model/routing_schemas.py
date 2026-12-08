"""Public input for model routing, with write-only credentials and optimistic revisions."""

from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from nexus.sdk.agent.acp_models import ACPEffortOption
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from ..common.pagination import MAX_INTEGER_ID
from ..common.schemas import EncodableText

Scope = Literal["personal", "global"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ModelName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Revision = Annotated[int, Field(ge=1, le=MAX_INTEGER_ID)]
Key = Annotated[SecretStr, Field(min_length=1, max_length=4096)]


class Input(EncodableText):
    model_config = ConfigDict(extra="forbid")


class ProviderFields(Input):
    name: Name
    protocol: Name
    base_url: Annotated[str, Field(max_length=300)]

    @field_validator("base_url")
    @classmethod
    def endpoint(cls, value: str) -> str:
        url = value.strip().rstrip("/")
        if not url:
            return url
        parts = urlsplit(url)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError("Use an HTTP or HTTPS endpoint without embedded credentials.")
        if parts.port == 0 or parts.query or parts.fragment:
            raise ValueError("The endpoint cannot contain a query or fragment.")
        return url


class ProviderCreate(ProviderFields):
    scope: Scope = "personal"
    api_key: Key


class ProviderUpdate(ProviderFields):
    expected_revision: Revision
    api_key: Key | None = None


class RouteCreate(Input):
    provider_id: Annotated[int, Field(ge=1, le=MAX_INTEGER_ID)]
    model: ModelName


class IfCurrent(Input):
    expected_revision: Revision


class RouteUpdate(IfCurrent):
    model: ModelName


class Probe(IfCurrent):
    executor_id: Name | None = None


class Activate(IfCurrent):
    expected_policy_revision: Revision


class PolicyChange(IfCurrent):
    executor_id: Name
    route_id: Annotated[int, Field(ge=1, le=MAX_INTEGER_ID)] | None = None


class ExecutorRead(BaseModel):
    installed: bool
    adapter_version: str | None
    cli_version: str | None
    image_digest: str
    scanned_at: datetime
    id: str
    name: str
    protocols: list[str]


class PolicyRead(BaseModel):
    executor_id: str
    active_route_id: int | None
    revision: int


class ProviderRead(ProviderFields):
    id: int
    scope: Scope
    has_api_key: bool
    revision: int


class RouteRead(BaseModel):
    id: int
    model: str
    provider_id: int
    revision: int
    verified: bool
    tested_at: datetime | None
    active: bool
    tested_executor: str | None = None


class RouteList(BaseModel):
    items: list[RouteRead]
    policy_revision: int
    protocols: list[str]


EffortValue = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class EffortSettings(BaseModel):
    current_effort: str | None = None
    available_efforts: list[ACPEffortOption] = Field(default_factory=list)


class EffectiveRead(BaseModel):
    source: Literal["personal", "global", "none"]
    model: str | None
    effort: EffortSettings | None = None


class CatalogRead(BaseModel):
    models: list[str]
