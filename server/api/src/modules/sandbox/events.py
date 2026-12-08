from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from .models import EventKind, SandboxEvent


def record(
    db: AsyncSession,
    kind: EventKind,
    *,
    actor_type: Literal["system", "admin", "user"] = "system",
    actor_id: int | None = None,
    conversation_id: str | None = None,
    instance_id: int | None = None,
    **detail: Any,
) -> None:
    db.add(
        SandboxEvent(
            kind=kind.value,
            actor_type=actor_type,
            actor_id=actor_id,
            conversation_id=conversation_id,
            instance_id=instance_id,
            detail=detail,
        )
    )
