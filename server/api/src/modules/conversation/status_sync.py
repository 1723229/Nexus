"""Copying what each running engine says about its conversation into the conversation row.

The sidebar, the project page and the schedule read the row, and the row is only as fresh as the last
pass. A conversation the engine reports as busy also keeps its sandbox from looking idle: the reaper's
clock starts again when the run ends, not when it began.
"""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from nexus.sdk.conversation.conversation_stats import ConversationStats
from pydantic import ValidationError
from sqlalchemy import Select, case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..gateway.keys import session_key
from ..sandbox.models import InstanceState, SandboxInstance
from .engine_status import EngineStatusError, engine_info
from .models import Conversation, ExecutionStatus
from .schemas import TITLE_MAX_LENGTH

logger = logging.getLogger(__name__)

BUSY = frozenset({ExecutionStatus.RUNNING.value, ExecutionStatus.WAITING_FOR_CONFIRMATION.value})
"""A conversation in one of these is doing something, so its sandbox is in use."""

STORED = frozenset(status.value for status in ExecutionStatus)

METRIC_KEYS = ("accumulated_cost", "max_budget_per_task", "accumulated_token_usage")
"""The parts of the engine's metrics the frontend reads; the rest are not kept."""

BATCH = 200


@dataclass
class Synced:
    """What one pass did."""

    looked_at: int = 0
    changed: int = 0
    unreachable: int = 0


def stored_status(reported: str) -> str | None:
    """The status the table holds for what the engine reported, or ``None`` when it must not be written.

    ``deleting`` is the delete route's own business and is never copied; a status this code does not know
    is left alone rather than guessed at.
    """
    return reported if reported in STORED else None


def public_metrics(metrics: dict[str, Any]) -> dict[str, Any]:
    kept = {key: metrics[key] for key in METRIC_KEYS if key in metrics}
    usage = kept.get("accumulated_token_usage")
    if isinstance(usage, dict):
        token_fields = (
            "prompt_tokens",
            "completion_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "reasoning_tokens",
            "context_window",
            "per_turn_token",
        )
        kept["accumulated_token_usage"] = {key: usage[key] for key in token_fields if key in usage}
    return kept


def kept_metrics(info: dict[str, Any]) -> dict[str, Any]:
    """Public totals, including engines that only report per-model statistics."""
    metrics = info.get("metrics")
    if isinstance(metrics, dict):
        return public_metrics(metrics)
    stats = info.get("stats")
    if not isinstance(stats, dict) or not stats.get("usage_to_metrics"):
        return {}
    try:
        combined = ConversationStats.model_validate(stats).get_combined_metrics().get_snapshot()
    except ValidationError:
        return {}
    return public_metrics(combined.model_dump())


async def _running_instances(db: AsyncSession, *, only: Select | None = None) -> AsyncIterator[Any]:
    # Bound the pass even if new sandboxes are created faster than the engine replies.
    last_id = await db.scalar(select(func.max(SandboxInstance.id)))
    cursor = 0
    query = (
        select(
            SandboxInstance.id,
            SandboxInstance.conversation_id,
            SandboxInstance.endpoint,
            SandboxInstance.key_generation,
            Conversation.execution_status,
            Conversation.title,
            Conversation.metrics,
        )
        .join(Conversation, Conversation.id == SandboxInstance.conversation_id)
        .where(
            SandboxInstance.state == InstanceState.RUNNING.value,
            SandboxInstance.endpoint.is_not(None),
            Conversation.is_deleted.is_(False),
        )
        .order_by(SandboxInstance.id)
        .limit(BATCH)
    )
    if only is not None:
        query = query.where(Conversation.id.in_(only))
    await db.commit()
    while last_id is not None and cursor < last_id:
        rows = (await db.execute(query.where(SandboxInstance.id > cursor, SandboxInstance.id <= last_id))).all()
        await db.commit()
        if not rows:
            break
        for row in rows:
            yield row
        cursor = rows[-1].id


async def sync_status(db: AsyncSession, *, client: httpx.AsyncClient, master_key: str, only: Select | None = None) -> Synced:
    """One pass over the running sandboxes; a sandbox that does not answer keeps the row it had."""
    report = Synced()
    async for instance_id, conversation_id, endpoint, generation, status, title, metrics in _running_instances(db, only=only):
        report.looked_at += 1
        try:
            info = await engine_info(
                client, str(endpoint), session_key(master_key, str(conversation_id), generation), str(conversation_id)
            )
        except EngineStatusError:
            report.unreachable += 1
            continue
        if info is None:
            report.unreachable += 1
            continue

        now = datetime.now(UTC)
        reported = stored_status(str(info["execution_status"]))
        changes: dict[str, Any] = {}
        if reported is not None and reported != status:
            changes["execution_status"] = reported
        engine_title = info.get("title")
        if isinstance(engine_title, str) and engine_title.strip() and not title:
            # A user can rename the conversation while the engine request is in flight.
            changes["title"] = case(
                (Conversation.title.is_not_distinct_from(title), engine_title.strip()[:TITLE_MAX_LENGTH]),
                else_=Conversation.title,
            )
        engine_metrics = kept_metrics(info)
        if engine_metrics and engine_metrics != metrics:
            changes["metrics"] = engine_metrics

        same_instance = (
            SandboxInstance.id == instance_id,
            SandboxInstance.key_generation == generation,
            SandboxInstance.state == InstanceState.RUNNING.value,
        )
        if changes:
            # Recovery locks the conversation first. Wait for it in a separate statement
            # so the following existence check sees the committed instance generation.
            await db.execute(select(Conversation.id).where(Conversation.id == conversation_id).with_for_update())
            current = select(SandboxInstance.id).where(*same_instance).exists()
            changed = await db.scalar(
                update(Conversation)
                .where(Conversation.id == conversation_id, Conversation.is_deleted.is_(False), current)
                .values(**changes, updated_at=now)
                .returning(Conversation.id)
            )
            report.changed += int(changed is not None)
        if reported in BUSY:
            await db.execute(update(SandboxInstance).where(*same_instance).values(last_active_at=now))
        await db.commit()

    return report
