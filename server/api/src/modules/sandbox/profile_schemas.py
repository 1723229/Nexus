"""What the sandbox profile routes accept and answer."""

import re
from datetime import datetime
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..common.schemas import EncodableText, PartialUpdate, not_nullable_columns
from .models import SandboxProfile

NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")
FILE_PATH_PATTERN = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")

MAX_DOCKERFILE_BYTES = 64 * 1024
MAX_BUILD_FILES = 32
MAX_BUILD_FILE_BYTES = 256 * 1024
MAX_BUILD_BYTES = 1024 * 1024
MAX_ENVIRONMENT = 64

Name = Annotated[str, Field(min_length=1, max_length=100)]
Millicores = Annotated[int, Field(ge=100, le=64_000)]
Mebibytes = Annotated[int, Field(ge=256, le=262_144)]
Pids = Annotated[int, Field(ge=64, le=65_536)]


def _check_name(value: str) -> str:
    if not NAME_PATTERN.match(value):
        raise ValueError("a name uses letters, digits, underscores and hyphens only")

    return value


def _check_dockerfile(value: str) -> str:
    if len(value.encode()) > MAX_DOCKERFILE_BYTES:
        raise ValueError(f"the Dockerfile is over {MAX_DOCKERFILE_BYTES} bytes")

    return value


def _check_files(value: dict[str, str]) -> dict[str, str]:
    if len(value) > MAX_BUILD_FILES:
        raise ValueError(f"at most {MAX_BUILD_FILES} build files")

    total = 0
    for path, text in value.items():
        if len(path) > 200 or not FILE_PATH_PATTERN.match(path) or any(part in ("", ".", "..") for part in path.split("/")):
            raise ValueError(f"{path!r} is not a plain relative path")
        if path == "Dockerfile":
            raise ValueError("the Dockerfile is its own field")
        size = len(text.encode())
        if size > MAX_BUILD_FILE_BYTES:
            raise ValueError(f"{path} is over {MAX_BUILD_FILE_BYTES} bytes")
        total += size
    if total > MAX_BUILD_BYTES:
        raise ValueError(f"the build files are over {MAX_BUILD_BYTES} bytes together")

    return value


def _check_environment(value: dict[str, str]) -> dict[str, str]:
    if len(value) > MAX_ENVIRONMENT:
        raise ValueError(f"at most {MAX_ENVIRONMENT} variables")
    for key, text in value.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", key) or key.startswith("NEXUS_") or key == "HOME":
            raise ValueError(f"{key!r} is not a variable a profile may set")
        if len(text) > 4096:
            raise ValueError(f"the value of {key} is over 4096 characters")

    return value


class SandboxProfileCreate(EncodableText):
    """A profile to add; it has no image until it is built."""

    model_config = ConfigDict(extra="forbid")

    name: Name
    description: Annotated[str | None, Field(max_length=2000)] = None
    dockerfile: str
    build_files: dict[str, str] = Field(default_factory=dict)
    environment: dict[str, str] = Field(default_factory=dict)
    cpu_millicores: Millicores = 1500
    memory_mib: Mebibytes = 2048
    pids_limit: Pids = 512

    _name = field_validator("name")(_check_name)
    _dockerfile = field_validator("dockerfile")(_check_dockerfile)
    _files = field_validator("build_files")(_check_files)
    _environment = field_validator("environment")(_check_environment)


class SandboxProfileUpdate(EncodableText, PartialUpdate):
    """A sparse change: what is omitted stays."""

    model_config = ConfigDict(extra="forbid")

    NOT_NULLABLE: ClassVar[tuple[str, ...]] = (*not_nullable_columns(SandboxProfile), "build_files", "environment")

    name: Name | None = None
    description: Annotated[str | None, Field(max_length=2000)] = None
    dockerfile: str | None = None
    build_files: dict[str, str] | None = None
    environment: dict[str, str] | None = None
    cpu_millicores: Millicores | None = None
    memory_mib: Mebibytes | None = None
    pids_limit: Pids | None = None
    is_default: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _check_name(value)

    @field_validator("dockerfile")
    @classmethod
    def _dockerfile(cls, value: str | None) -> str | None:
        return None if value is None else _check_dockerfile(value)

    @field_validator("build_files")
    @classmethod
    def _files(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        return None if value is None else _check_files(value)

    @field_validator("environment")
    @classmethod
    def _environment(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        return None if value is None else _check_environment(value)


class SandboxProfileSummary(BaseModel):
    """What any signed-in account may know of a profile: enough to choose one."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    build_status: str
    is_default: bool
    cpu_millicores: int
    memory_mib: int
    pids_limit: int


class SandboxProfileRead(SandboxProfileSummary):
    """The whole profile, for administrators."""

    dockerfile: str
    build_files: dict[str, str]
    environment: dict[str, str]
    image_tag: str | None
    image_digest: str | None
    build_log: str | None
    probed_at: datetime | None
    build_started_at: datetime | None
    created_at: datetime
