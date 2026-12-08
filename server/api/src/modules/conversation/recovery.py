"""Make the original, persisted conversation reachable without running its agent."""

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..gateway.access import authorize
from ..gateway.keys import session_key
from ..model.personal import memory_enabled, user_dir
from ..model.sealing import unseal
from ..sandbox.driver import SandboxDriver, SandboxImageMissing
from ..sandbox.events import record
from ..sandbox.launch import LaunchSpec
from ..sandbox.models import EventKind, InstanceState, SandboxInstance, SandboxProfile
from ..sandbox.quota import effective, limits
from ..skill.materialize import DONE, version_dir
from ..skill.models import SkillFile
from .creation import Provisioning, wait_alive
from .engine_status import EngineStatusError, engine_info
from .exceptions import (
    ConversationNotFoundError,
    SandboxDataMissingError,
    SandboxImageUnavailableError,
    SandboxLimitReachedError,
    SandboxStartFailedError,
)
from .launch import keep_codex_plugins_off, launch_spec, session_dirs
from .models import Conversation
from .reaper import EngineCheck, make_room
from .reservation import RESERVATION_LOCK, has_room

logger = logging.getLogger(__name__)


async def _wait_readable(client: httpx.AsyncClient, endpoint: str, key: str, cid: str, deadline: float) -> None:
    """A catalog entry can precede ownership of the persisted event log after an unclean stop."""
    catalog_verified = False
    while time.monotonic() < deadline:
        answer = await client.get(
            f"{endpoint}/api/conversations/{cid}/events/count",
            headers={"x-session-api-key": key},
            timeout=min(10, max(0.1, deadline - time.monotonic())),
        )
        if answer.status_code == 200 and type(answer.json()) is int:
            return
        if answer.status_code != 404:
            raise EngineStatusError(f"event count returned {answer.status_code}")
        if not catalog_verified:
            if await engine_info(client, endpoint, key, cid) is None:
                raise SandboxDataMissingError()
            catalog_verified = True
        await asyncio.sleep(1)
    raise EngineStatusError("event log did not become readable before the deadline")


async def _restore_spec(db: AsyncSession, row: Conversation, instance: SandboxInstance, config: Provisioning) -> LaunchSpec:
    dirs = session_dirs(config.data_dir, row.id)
    home = user_dir(config.data_dir, row.owner_id)
    snapshot = row.injected.get("sandbox")
    if snapshot is None:
        # Conversations created before launch settings were recorded.
        memory = memory_enabled(home) and (dirs.memory_mount.is_dir() or (dirs.workspace / ".nexus" / "memory").is_dir())
        profile = await db.get(SandboxProfile, row.sandbox_profile_id) if row.sandbox_profile_id is not None else None
        cpu = profile.cpu_millicores if profile else None
        memory_mib = profile.memory_mib if profile else None
        pids = profile.pids_limit if profile else None
        environment = profile.environment if profile else {}
        versions = [item["version_id"] for item in row.injected.get("skills", [])]
        with_files = await db.scalars(select(SkillFile.version_id).where(SkillFile.version_id.in_(versions)).distinct())
        versions = sorted(set(with_files) | {v for v in versions if version_dir(config.data_dir, v).is_dir()})
    else:
        memory = snapshot["memory"] is True
        cpu = snapshot["cpu_millicores"]
        memory_mib = snapshot["memory_mib"]
        pids = snapshot["pids_limit"]
        environment = json.loads(unseal(config.master_key, snapshot["environment"]))
        versions = snapshot["skill_versions"]

    memory_dir = home / "memory" if memory else None
    if memory_dir is not None and not memory_dir.exists():
        # Older project conversations only provisioned the project's shared directory.
        memory_dir.mkdir(parents=True, exist_ok=True)
        memory_dir.chmod(0o777)
    skill_dirs = tuple(version_dir(config.data_dir, v) for v in versions)
    required = [dirs.conversations / UUID(row.id).hex, dirs.persistence, dirs.home, dirs.workspace]
    if not instance.image_digest or not all(path.is_dir() for path in required):
        raise SandboxDataMissingError()
    ceilings = await limits(db, row.owner_id)
    if not keep_codex_plugins_off(dirs.home):
        logger.info("conversation %s keeps the codex home it was started with; its plugin sync is not turned off", row.id)
    spec = launch_spec(
        conversation_id=row.id,
        image=instance.image_digest,
        dirs=dirs,
        master_key=config.master_key,
        key_generation=instance.key_generation,
        memory=memory_dir,
        skill_dirs=skill_dirs,
        cpu_millicores=effective(cpu, ceilings.cpu_millicores, LaunchSpec.cpu_millicores, host=config.host_cpu_millicores),
        memory_mib=effective(memory_mib, ceilings.memory_mib, LaunchSpec.memory_mib, host=config.host_memory_mib),
        pids_limit=effective(pids, ceilings.pids_limit, LaunchSpec.pids_limit),
        environment=environment,
    )
    if not all(Path(mount.source).is_dir() for mount in spec.mounts) or not all((d / DONE).is_file() for d in skill_dirs):
        raise SandboxDataMissingError()
    return spec


async def _restore(
    db: AsyncSession,
    row: Conversation,
    instance: SandboxInstance,
    driver: SandboxDriver,
    config: Provisioning,
    client: httpx.AsyncClient,
) -> None:
    # The instance row is locked throughout launch. A worker crash releases the lock;
    # its successor can adopt a container already started with this generation.
    try:
        spec = await _restore_spec(db, row, instance, config)
        running = await driver.launch(spec)
        key = session_key(config.master_key, row.id, instance.key_generation)
        deadline = time.monotonic() + config.alive_timeout_seconds
        await wait_alive(client, running.endpoint, key, config.alive_timeout_seconds)
        await _wait_readable(client, running.endpoint, key, row.id, deadline)
    except Exception as error:
        logger.exception("Restore failed for conversation %s, instance %s", row.id, instance.id)
        try:
            await driver.stop(row.id)
            instance.state = InstanceState.FAILED.value
        except Exception:
            logger.exception("Could not stop failed restore %s", instance.id)
            instance.state = InstanceState.STOPPING.value
        record(
            db,
            EventKind.START_FAILED,
            conversation_id=row.id,
            instance_id=instance.id,
            operation="restore",
            reason=type(error).__name__,
        )
        await db.commit()
        if isinstance(error, SandboxDataMissingError):
            raise
        if isinstance(error, SandboxImageMissing):
            raise SandboxImageUnavailableError() from error
        raise SandboxStartFailedError() from error

    instance.endpoint = running.endpoint
    instance.container_id = running.container_id
    instance.memory_mib = spec.memory_mib
    instance.cpu_millicores = spec.cpu_millicores
    instance.pids_limit = spec.pids_limit
    instance.started_at = instance.last_active_at = datetime.now(UTC)
    instance.state = InstanceState.RUNNING.value
    record(db, EventKind.CREATED, conversation_id=row.id, instance_id=instance.id, operation="restore")
    await db.commit()


async def ensure_runtime(
    db: AsyncSession,
    conversation_id: str,
    user_id: int,
    *,
    driver: SandboxDriver,
    config: Provisioning,
    client: httpx.AsyncClient,
    disconnected_generation: int | None = None,
    scoped: bool = False,
) -> None:
    deadline = time.monotonic() + config.alive_timeout_seconds
    reclaim_attempted = False
    while time.monotonic() < deadline:
        row = await authorize(db, conversation_id, user_id, scoped=scoped, lock=True)
        if row is None:
            raise ConversationNotFoundError()
        instance = await db.scalar(
            select(SandboxInstance)
            .where(SandboxInstance.conversation_id == conversation_id)
            .order_by(SandboxInstance.id.desc())
            .limit(1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if instance is None:
            raise SandboxDataMissingError()
        if instance.state == InstanceState.RUNNING.value:
            # If this very generation just refused the connection, Docker can
            # confirm its removal without a second DNS/connect timeout.
            gone = instance.key_generation == disconnected_generation and conversation_id not in await driver.conversations()
            key = session_key(config.master_key, conversation_id, instance.key_generation)
            if instance.endpoint and not gone:
                try:
                    await _wait_readable(client, instance.endpoint, key, conversation_id, deadline)
                except (httpx.HTTPError, EngineStatusError, ValueError):
                    pass
                else:
                    instance.last_active_at = datetime.now(UTC)
                    instance.lease_generation += 1
                    await db.commit()
                    return
            # A transient engine failure must not destroy a live container.
            if not gone and conversation_id in await driver.conversations():
                raise SandboxStartFailedError()
            instance.state = InstanceState.REMOVED.value
            instance.removed_at = datetime.now(UTC)
        if instance.state in (InstanceState.REMOVED.value, InstanceState.FAILED.value):
            if not instance.image_digest:
                raise SandboxDataMissingError()
            profile_id = instance.profile_id
            image_digest = instance.image_digest
            key_generation = instance.key_generation + 1
            lease_generation = instance.lease_generation + 1
            await db.flush()
            await db.execute(select(func.pg_advisory_xact_lock(RESERVATION_LOCK)))
            if not await has_room(db, user_id, config.max_live, config.max_per_user):
                # Another request may restore or delete this conversation while we reclaim a slot.
                await db.commit()
                if reclaim_attempted:
                    raise SandboxLimitReachedError()
                reclaim_attempted = True
                await make_room(
                    db,
                    user_id=user_id,
                    max_live=config.max_live,
                    max_per_user=config.max_per_user,
                    driver=driver,
                    check=EngineCheck(client=client, master_key=config.master_key),
                )
                continue
            db.add(
                SandboxInstance(
                    conversation_id=row.id,
                    profile_id=profile_id,
                    image_digest=image_digest,
                    key_generation=key_generation,
                    lease_generation=lease_generation,
                )
            )
            # Publish the slot and release the global quota lock before talking to Docker.
            await db.commit()
            continue
        if instance.state == InstanceState.CREATING.value and instance.image_digest:
            await _restore(db, row, instance, driver, config, client)
            return
        # An initial create or a stop owns this instance. Never race its Docker operation.
        await db.commit()
        await asyncio.sleep(0.5)
    raise SandboxStartFailedError()
