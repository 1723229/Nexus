"""Bringing the database and the Docker daemon back in line.

Docker is the truth about which containers exist; the database is the truth about which ones should.
One pass makes three corrections:

- an instance the database holds as running or stopping whose container is gone becomes removed, and
  a conversation still marked as running or waiting goes back to idle, since nothing is running it;
- an instance left stopping whose container still exists is stopped again and then becomes removed;
- a container of this deployment that has no active instance in the database is stopped.

The database is read before the daemon is listed. An instance that is running in that read had its
container before it, so a container missing from the later listing really is gone. A container the
listing shows and the read did not may be one a creation has just started, so the database is asked
again right before it is stopped. An instance that is still creating counts as active: the creation
flow starts the container before it marks the instance running.

An advisory lock serialises snapshots. Each subsequent stop verifies the observed generation
under a row lock so a late retry cannot stop a restored container occupying the same Docker name.

A committed reservation that never finished starting is retired after a grace period. Live
launches hold their conversation and instance rows, so the sweep skips them.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..sandbox.driver import SandboxDriver
from ..sandbox.events import record
from ..sandbox.models import ACTIVE_STATES, EventKind, InstanceState, SandboxInstance
from .lifecycle import finish_stop
from .models import Conversation, ExecutionStatus

logger = logging.getLogger(__name__)

RECONCILE_LOCK = 7_265_003
START_GRACE = timedelta(minutes=5)

BUSY = (ExecutionStatus.RUNNING.value, ExecutionStatus.WAITING_FOR_CONFIRMATION.value)
"""What a conversation reads as while something runs it; with no container it cannot be true."""


@dataclass
class Report:
    """What one pass changed, by conversation id."""

    vanished: list[str] = field(default_factory=list)
    retried: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


async def _has_active_instance(db: AsyncSession, conversation_id: str) -> bool:
    found = await db.execute(
        select(SandboxInstance.id)
        .where(SandboxInstance.conversation_id == conversation_id, SandboxInstance.state.in_(ACTIVE_STATES))
        .limit(1)
    )

    return found.first() is not None


async def _mark_vanished(db: AsyncSession, conversation_ids: list[str], instance_ids: list[int]) -> list[str]:
    now = datetime.now(UTC)
    # Match ensure/delete lock order, then retire only the observed incarnation.
    await db.execute(
        select(Conversation.id).where(Conversation.id.in_(conversation_ids)).order_by(Conversation.id).with_for_update()
    )
    retired = await db.execute(
        update(SandboxInstance)
        .where(
            SandboxInstance.id.in_(instance_ids),
            SandboxInstance.state.in_((InstanceState.RUNNING.value, InstanceState.STOPPING.value)),
        )
        .values(
            state=InstanceState.REMOVED.value,
            removed_at=now,
            key_generation=SandboxInstance.key_generation
            + case((SandboxInstance.state == InstanceState.RUNNING.value, 1), else_=0),
        )
        .returning(SandboxInstance.id, SandboxInstance.conversation_id)
    )
    changed = []
    for instance_id, conversation_id in retired:
        changed.append(conversation_id)
        record(db, EventKind.RECONCILE_REMOVED, conversation_id=conversation_id, instance_id=instance_id, reason="vanished")
    await db.execute(
        update(Conversation)
        .where(Conversation.id.in_(changed), Conversation.execution_status.in_(BUSY))
        .values(execution_status=ExecutionStatus.IDLE.value, updated_at=now)
    )
    return sorted(changed)


async def reconcile(db: AsyncSession, *, driver: SandboxDriver) -> Report | None:
    """One pass; ``None`` when another worker holds the lock."""
    acquired = await db.scalar(select(func.pg_try_advisory_xact_lock(RECONCILE_LOCK)))
    if not acquired:
        await db.rollback()
        return None

    rows = (
        await db.execute(
            select(
                SandboxInstance.id, SandboxInstance.conversation_id, SandboxInstance.state, SandboxInstance.key_generation
            ).where(SandboxInstance.state.in_(ACTIVE_STATES))
        )
    ).all()
    active = {row.conversation_id: row for row in rows}
    present = set(await driver.conversations())

    report = Report()
    report.vanished = sorted(
        conversation_id
        for conversation_id, row in active.items()
        if row.state in (InstanceState.RUNNING.value, InstanceState.STOPPING.value) and conversation_id not in present
    )
    if report.vanished:
        report.vanished = await _mark_vanished(db, report.vanished, [active[c].id for c in report.vanished])
    await db.commit()

    for conversation_id in sorted(c for c, row in active.items() if row.state == InstanceState.STOPPING.value and c in present):
        try:
            if await finish_stop(
                db, conversation_id, active[conversation_id].key_generation, driver, event=EventKind.RECONCILE_REMOVED
            ):
                report.retried.append(conversation_id)
        except Exception:
            await db.rollback()
            logger.exception("could not stop the container of conversation %s again", conversation_id)
            report.failed.append(conversation_id)

    for conversation_id in sorted(present - active.keys()):
        # An ephemeral model test owns a container while its database lease is held.
        if not await db.scalar(select(func.pg_try_advisory_xact_lock(7265022, func.hashtext(conversation_id)))):
            await db.rollback()
            continue
        await db.execute(select(Conversation.id).where(Conversation.id == conversation_id).with_for_update())
        if await _has_active_instance(db, conversation_id):
            await db.rollback()
            continue

        try:
            if conversation_id not in await driver.conversations():
                await db.rollback()
                continue
            await driver.stop(conversation_id)
        except Exception:
            await db.rollback()
            logger.exception("could not stop the orphan container of conversation %s", conversation_id)
            report.failed.append(conversation_id)
            continue
        record(db, EventKind.RECONCILE_ORPHAN_STOPPED, conversation_id=conversation_id)
        await db.commit()
        report.orphans.append(conversation_id)

    now = datetime.now(UTC)
    abandoned = await db.execute(
        select(SandboxInstance.id, SandboxInstance.conversation_id, SandboxInstance.image_digest)
        .join(Conversation, Conversation.id == SandboxInstance.conversation_id)
        .where(
            SandboxInstance.state == InstanceState.CREATING.value,
            SandboxInstance.created_at < now - START_GRACE,
        )
        .with_for_update(of=(Conversation, SandboxInstance), skip_locked=True)
    )
    expired = abandoned.all()
    if expired:
        await db.execute(
            update(SandboxInstance)
            .where(SandboxInstance.id.in_([row.id for row in expired]))
            .values(state=InstanceState.STOPPING.value, key_generation=SandboxInstance.key_generation + 1)
        )
        for row in expired:
            record(
                db,
                EventKind.START_FAILED,
                conversation_id=row.conversation_id,
                instance_id=row.id,
                operation="create" if row.image_digest is None else "restore",
                reason="startup_expired",
            )
        # A first launch never committed conversation state. In contrast, a failed restore must keep the original.
        first_starts = [row.conversation_id for row in expired if row.image_digest is None]
        if first_starts:
            await db.execute(
                update(Conversation)
                .where(Conversation.id.in_(first_starts), Conversation.is_deleted.is_(False))
                .values(is_deleted=True, deleted_at=now, updated_at=now)
            )
    await db.commit()
    return report
