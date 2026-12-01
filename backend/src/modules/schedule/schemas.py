from typing import Annotated, Literal

from pydantic import Field

from ..common.schemas import EncodableText


class ScheduleCreate(EncodableText):
    project_id: Annotated[int, Field(ge=1)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    cron: Annotated[str, Field(min_length=1, max_length=256)]
    prompt: Annotated[str, Field(min_length=1, max_length=100_000)]
    timezone: Annotated[str, Field(min_length=1, max_length=80)] = "UTC"
    provider: Annotated[str | None, Field(default=None, max_length=80)] = None
    agent_id: Annotated[int | str | None, Field(default=None)] = None
    # skip: a fire while the previous run is still going is recorded as skipped; allow: it runs beside it.
    overlap_policy: Literal["skip", "allow"] = "skip"
    enabled: bool = True
