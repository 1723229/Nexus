"""Request and response schemas of the MCP server registry.

A server is defined once and put in force by bindings. Its env and headers carry secret values: they
go in on create and update and never come out, a response shows the names with every value as MASK.
On update a value of MASK keeps what is stored, null deletes the name, any other string sets it.
"""

from datetime import datetime
from typing import Annotated, ClassVar, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..common.schemas import EncodableText, PartialUpdate
from .urls import URL_MAX_LENGTH

NAME_PATTERN = r"^[a-zA-Z0-9_-]+$"
SecretName = Annotated[str, Field(min_length=1, max_length=128)]
SECRET_VALUE_MAX = 4096
ARGS_MAX = 64
ARG_MAX = 2000
SECRETS_MAX = 64

Transport = Literal["stdio", "http", "sse"]
Scope = Literal["global", "user"]

Name = Annotated[str, Field(description="Name the agent sees", min_length=1, max_length=100, pattern=NAME_PATTERN)]
Command = Annotated[str, Field(description="Program to run, without arguments", min_length=1, max_length=500, pattern=r"^\S+$")]
Args = Annotated[list[Annotated[str, Field(max_length=ARG_MAX)]], Field(max_length=ARGS_MAX)]
Timeout = Annotated[float, Field(description="Seconds a call may take", ge=1, le=3600)]


def _plain_http_url(value: str) -> str:
    """The address, refused unless http or https with a host, no credentials and a real port."""
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("must be an http or https URL without credentials")
    if parts.port is not None and parts.port < 1:
        raise ValueError("has a port that is not one")

    return value


def _bounded(values: dict[str, str] | dict[str, str | None]) -> None:
    if len(values) > SECRETS_MAX:
        raise ValueError(f"holds more than {SECRETS_MAX} names")

    for name, value in values.items():
        if not name or len(name) > 128 or (value is not None and len(value) > SECRET_VALUE_MAX):
            raise ValueError("has a name that is empty or too long, or a value that is too long")


class OAuthClient(EncodableText):
    model_config = ConfigDict(extra="forbid")
    client_id: Annotated[str, Field(min_length=1, max_length=500)]
    authorization_endpoint: Annotated[str, Field(max_length=URL_MAX_LENGTH)]
    token_endpoint: Annotated[str, Field(max_length=URL_MAX_LENGTH)]
    revocation_endpoint: Annotated[str | None, Field(max_length=URL_MAX_LENGTH)] = None
    scope: Annotated[str, Field(max_length=500)] = ""

    @field_validator("authorization_endpoint", "token_endpoint", "revocation_endpoint")
    @classmethod
    def _https(cls, value: str | None) -> str | None:
        if value is not None and (
            not _plain_http_url(value).startswith("https://") or urlsplit(value).fragment or urlsplit(value).query
        ):
            raise ValueError("OAuth endpoints must use HTTPS without query parameters or fragments.")
        return value


class McpServerCreate(EncodableText):
    """Define a server and put it in force in one scope."""

    model_config = ConfigDict(extra="forbid")
    oauth: OAuthClient | None = None
    name: Name
    transport: Transport
    scope: Scope = "user"
    description: Annotated[str | None, Field(max_length=2000)] = None
    command: Command | None = None
    args: Args = Field(default_factory=list)
    url: Annotated[str | None, Field(min_length=1, max_length=URL_MAX_LENGTH)] = None
    timeout: Timeout | None = None
    env: dict[SecretName, str] = Field(default_factory=dict, repr=False)
    headers: dict[SecretName, str] = Field(default_factory=dict, repr=False)
    enabled: bool = True

    @field_validator("url")
    @classmethod
    def _http(cls, value: str | None) -> str | None:
        return None if value is None else _plain_http_url(value)

    @field_validator("env", "headers")
    @classmethod
    def _within_bounds(cls, value: dict[str, str]) -> dict[str, str]:
        _bounded(value)

        return value

    @model_validator(mode="after")
    def _consistent(self) -> "McpServerCreate":
        if self.transport == "stdio":
            if self.oauth or not self.command or self.url is not None or self.headers or self.timeout is not None:
                raise ValueError("a stdio server needs a command and takes no url, headers or timeout")
        elif not self.url or self.command is not None or self.args or self.env:
            raise ValueError("a remote server needs a url and takes no command, args or env")

        if self.oauth and (not self.url or not self.url.startswith("https://") or self.headers):
            raise ValueError("OAuth requires an HTTPS resource without stored headers.")
        return self


class McpServerUpdate(EncodableText, PartialUpdate):
    """Change a definition: omit a field to keep it. The transport cannot change."""

    model_config = ConfigDict(extra="forbid")
    NOT_NULLABLE: ClassVar[tuple[str, ...]] = ("name", "env", "headers")

    oauth: OAuthClient | None = None
    name: Name | None = None
    description: Annotated[str | None, Field(max_length=2000)] = None
    command: Command | None = None
    args: Args | None = None
    url: Annotated[str | None, Field(min_length=1, max_length=URL_MAX_LENGTH)] = None
    timeout: Timeout | None = None
    env: dict[SecretName, str | None] | None = Field(default=None, repr=False)
    headers: dict[SecretName, str | None] | None = Field(default=None, repr=False)

    @field_validator("url")
    @classmethod
    def _http(cls, value: str | None) -> str | None:
        return None if value is None else _plain_http_url(value)

    @field_validator("env", "headers")
    @classmethod
    def _within_bounds(cls, value: dict[str, str | None] | None) -> dict[str, str | None] | None:
        if value is not None:
            _bounded(value)

        return value


class McpStoredTestRequest(EncodableText):
    """Test a stored server; the only choice is how long to wait."""

    timeout: float = Field(default=15.0, gt=0, le=120)


class McpBindingRead(BaseModel):
    """Where a server is in force."""

    id: int
    mcp_server_id: int
    scope: Scope
    name: str
    user_id: int | None = None
    enabled: bool


class McpBindingCreate(EncodableText):
    """Put an existing server in force in one more scope."""

    model_config = ConfigDict(extra="forbid")
    scope: Scope = "user"
    enabled: bool = True


class McpBindingUpdate(EncodableText):
    """Switch a binding on or off; the server keeps its whole configuration."""

    enabled: bool


class McpVersionRead(BaseModel):
    id: int
    version: int
    transport: Transport
    config: dict
    created_at: datetime


class McpServerRead(BaseModel):
    """A server as the caller sees it: every secret value hidden, with the bindings the caller may see."""

    oauth: OAuthClient | None = None
    version_id: int | None
    id: int
    name: str
    transport: Transport
    description: str | None = None
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    url: str | None = None
    timeout: float | None = None
    secrets: dict[str, dict[str, str]] = Field(default_factory=dict)
    created_by: int
    created_at: datetime
    updated_at: datetime | None = None
    bindings: list[McpBindingRead] = Field(default_factory=list)
