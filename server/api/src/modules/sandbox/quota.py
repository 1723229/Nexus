"""What sandboxes may use, as the administrator has set it, read when it is needed.

The platform row says how many sandboxes the host runs, how long one may sit idle and how long a deleted
conversation's directory is kept. It also holds ceilings for one sandbox. A user's row may lower or raise
what a user may have; whatever it leaves unset is the platform's. A row is read at the moment of use, so a
change takes effect on the next request and needs no restart.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import SandboxQuota

DEFAULT_MAX_LIVE = 8
DEFAULT_MAX_PER_USER = 5
DEFAULT_IDLE_MINUTES = 10
DEFAULT_RETAIN_DAYS = 7
DEFAULT_PLANNING_MEMORY_MIB = 768
DEFAULT_RESERVE_PERCENT = 20


@dataclass(frozen=True)
class Limits:
    """The numbers one request is held to."""

    max_live: int
    max_per_user: int
    idle_minutes: int
    retain_days: int
    memory_mib: int | None
    cpu_millicores: int | None
    pids_limit: int | None
    planning_memory_mib: int
    reserve_percent: int


async def limits(db: AsyncSession, user_id: int | None = None) -> Limits:
    """The platform's limits, with the user's own row laid over them."""
    rows = (
        await db.scalars(
            select(SandboxQuota).where(
                (SandboxQuota.scope == "platform") | ((SandboxQuota.scope == "user") & (SandboxQuota.user_id == user_id))
            )
        )
    ).all()
    platform = next((row for row in rows if row.scope == "platform"), None)
    own = next((row for row in rows if row.scope == "user"), None)

    def pick(name: str) -> int | None:
        for row in (own, platform):
            value = getattr(row, name, None)
            if value is not None:
                return int(value)
        return None

    def with_default(name: str, default: int) -> int:
        value = pick(name)
        return default if value is None else value

    return Limits(
        max_live=with_default("max_live", DEFAULT_MAX_LIVE),
        max_per_user=with_default("max_per_user", DEFAULT_MAX_PER_USER),
        idle_minutes=with_default("idle_minutes", DEFAULT_IDLE_MINUTES),
        retain_days=with_default("retain_days", DEFAULT_RETAIN_DAYS),
        memory_mib=pick("memory_mib"),
        cpu_millicores=pick("cpu_millicores"),
        pids_limit=pick("pids_limit"),
        planning_memory_mib=with_default("planning_memory_mib", DEFAULT_PLANNING_MEMORY_MIB),
        reserve_percent=with_default("reserve_percent", DEFAULT_RESERVE_PERCENT),
    )


def effective(requested: int | None, ceiling: int | None, default: int, *, host: int | None = None) -> int:
    value = default if requested is None else requested
    capped = min(value, ceiling) if ceiling is not None else value
    return min(capped, host) if host is not None else capped
