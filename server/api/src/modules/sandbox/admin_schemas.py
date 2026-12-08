"""What the administrator's sandbox routes accept and answer."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ..common.schemas import EncodableText
from .models import SandboxEvent, SandboxQuota
from .quota import DEFAULT_PLANNING_MEMORY_MIB, DEFAULT_RESERVE_PERCENT

Count = Annotated[int, Field(ge=0, le=100_000)]
Minutes = Annotated[int, Field(ge=1, le=525_600)]
Days = Annotated[int, Field(ge=1, le=3_650)]
Millicores = Annotated[int, Field(ge=100, le=64_000)]
Mebibytes = Annotated[int, Field(ge=256, le=262_144)]
Pids = Annotated[int, Field(ge=64, le=65_536)]


class PlatformQuotaWrite(EncodableText):
    """Every platform limit. A ceiling left out is removed: the platform then sets none."""

    model_config = ConfigDict(extra="forbid")

    max_live: Count
    max_per_user: Count
    idle_minutes: Minutes
    retain_days: Days
    planning_memory_mib: Annotated[int, Field(ge=1, le=262_144)] = DEFAULT_PLANNING_MEMORY_MIB
    reserve_percent: Annotated[int, Field(ge=0, le=99)] = DEFAULT_RESERVE_PERCENT
    memory_mib: Mebibytes | None = None
    cpu_millicores: Millicores | None = None
    pids_limit: Pids | None = None


class UserQuotaWrite(EncodableText):
    """What one user's row overrides. A limit left out is the platform's."""

    model_config = ConfigDict(extra="forbid")

    max_per_user: Count | None = None
    memory_mib: Mebibytes | None = None
    cpu_millicores: Millicores | None = None
    pids_limit: Pids | None = None


class QuotaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    scope: str
    user_id: int | None
    max_live: int | None
    max_per_user: int | None
    idle_minutes: int | None
    retain_days: int | None
    planning_memory_mib: int | None
    reserve_percent: int | None
    memory_mib: int | None
    cpu_millicores: int | None
    pids_limit: int | None
    updated_at: datetime | None

    @classmethod
    def of(cls, row: SandboxQuota) -> "QuotaRead":
        return cls.model_validate(row)


class QuotaPage(BaseModel):
    platform: QuotaRead
    users: list[QuotaRead]


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    actor_type: str
    actor_id: int | None
    conversation_id: str | None
    instance_id: int | None
    detail: dict
    created_at: datetime

    @classmethod
    def of(cls, row: SandboxEvent) -> "EventRead":
        return cls.model_validate(row)


class EventPage(BaseModel):
    items: list[EventRead]
    next_page_id: int | None
