"""The request and the answer of the MCP connection test.

Only remote servers can be tested here. A request that names a command (stdio) does not validate, so it is
answered 422 before anything runs. ``auth`` and ``tool_call`` are not supported: ``auth`` must be absent, and
``tool_call`` is ignored, so the answer never carries a ``tool_result``.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..common.schemas import EncodableText
from .urls import URL_MAX_LENGTH

DEFAULT_NAME = "test-server"
DEFAULT_TEST_TIMEOUT = 15.0
MAX_HEADERS = 32
HEADER_NAME_MAX_LENGTH = 128
HEADER_VALUE_MAX_LENGTH = 4096


class McpTestServer(EncodableText):
    model_config = ConfigDict(extra="ignore")

    type: Literal["http", "shttp", "streamable-http", "sse"]
    url: str = Field(min_length=1, max_length=URL_MAX_LENGTH)
    headers: dict[str, str] = Field(default_factory=dict, max_length=MAX_HEADERS)
    auth: None = None

    @field_validator("headers")
    @classmethod
    def _bounded_headers(cls, headers: dict[str, str]) -> dict[str, str]:
        for name, value in headers.items():
            if not name or len(name) > HEADER_NAME_MAX_LENGTH or len(value) > HEADER_VALUE_MAX_LENGTH:
                raise ValueError("A header name or value is empty or too long.")

        return headers


class McpTestRequest(EncodableText):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(default=DEFAULT_NAME, min_length=1, max_length=128)
    server: McpTestServer
    timeout: float = Field(default=DEFAULT_TEST_TIMEOUT, gt=0, le=120)

    @model_validator(mode="before")
    @classmethod
    def _name_the_transport(cls, value: Any) -> Any:
        server = value.get("server") if isinstance(value, dict) else None
        if not isinstance(server, dict) or "type" in server:
            return value

        named = dict(server)
        transport = named.pop("transport", None) or ("stdio" if "command" in named else "http")

        return {**value, "server": {**named, "type": transport}}


class McpTestSuccess(BaseModel):
    ok: Literal[True] = True
    tools: list[str] = Field(default_factory=list)


class McpTestFailure(BaseModel):
    ok: Literal[False] = False
    error: str
    error_kind: Literal["timeout", "connection", "unknown"]


McpTestResponse = Annotated[McpTestSuccess | McpTestFailure, Field(discriminator="ok")]
