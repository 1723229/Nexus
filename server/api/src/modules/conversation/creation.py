"""Starting a conversation: choose its credentials, take its place, start its container, create it in the engine.

Credentials are chosen before a place is taken, so a caller with none never holds one. The place is
taken in its own transaction (see ``reservation``); everything after it can fail, and when it does the
instance is marked failed, the container is stopped and the conversation is hidden, so nothing is left
counting against the limits.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import settings
from ..gateway.keys import session_key
from ..mcp.resolve import resolve_for_session
from ..model.personal import memory_enabled, user_dir
from ..model.routing import choose, credential, pin_available
from ..model.routing import lock as lock_routing
from ..model.sealing import seal
from ..sandbox.driver import SandboxDriver
from ..sandbox.events import record
from ..sandbox.launch import LaunchSpec
from ..sandbox.models import EventKind, InstanceState, SandboxInstance
from ..sandbox.profile_service import SandboxProfileService
from ..sandbox.quota import effective, limits
from ..schedule import agent_tools
from ..skill.materialize import Materialized, materialize
from ..skill.service import resolve_for_session as resolve_skills
from .engine_status import engine_info
from .exceptions import (
    NoModelCredentialError,
    ReasoningEffortUnavailableError,
    SandboxLimitReachedError,
    SandboxStartFailedError,
)
from .launch import engine_request, launch_spec, prepare, session_dirs
from .models import Conversation
from .reaper import EngineCheck, make_room
from .reservation import Identity, reserve
from .schemas import ConversationCreate

logger = logging.getLogger(__name__)

ENGINE_CREATED = 201
ENGINE_WARMED = 200


@dataclass(frozen=True)
class Provisioning:
    """What starting a container needs that does not come from the request."""

    image: str
    data_dir: str
    master_key: str
    max_live: int
    max_per_user: int
    alive_timeout_seconds: float = 90
    host_memory_mib: int | None = None
    host_cpu_millicores: int | None = None


async def warm_up(client: httpx.AsyncClient, endpoint: str, key: str, conversation_id: str, timeout: float) -> bool:
    """Ask the engine to start the conversation's agent, so the first message does not wait for it.

    With the model defaults, the first message can still start the agent if warm-up fails.
    """
    try:
        answered = await client.post(
            f"{endpoint}/api/conversations/{conversation_id}/warmup", headers={"x-session-api-key": key}, timeout=timeout
        )
        if answered.status_code != ENGINE_WARMED:
            logger.info("warming up conversation %s answered %s", conversation_id, answered.status_code)
        return answered.status_code == ENGINE_WARMED
    except httpx.HTTPError as error:
        logger.info("warming up conversation %s failed: %s", conversation_id, type(error).__name__)
        return False


async def _apply_initial_effort(
    client: httpx.AsyncClient, endpoint: str, key: str, conversation_id: str, timeout: float, effort: str
) -> None:
    if not await warm_up(client, endpoint, key, conversation_id, timeout):
        raise SandboxStartFailedError()
    changed = await client.post(
        f"{endpoint}/api/conversations/{conversation_id}/switch_acp_effort",
        headers={"x-session-api-key": key},
        json={"effort": effort},
        timeout=timeout,
    )
    if changed.status_code in (400, 422):
        raise ReasoningEffortUnavailableError()
    changed.raise_for_status()
    info = await engine_info(client, endpoint, key, conversation_id)
    if info is None or info.get("current_effort") != effort:
        raise ReasoningEffortUnavailableError()


async def wait_alive(client: httpx.AsyncClient, endpoint: str, key: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            answered = await client.get(
                f"{endpoint}/alive", headers={"x-session-api-key": key}, timeout=min(5, max(0.1, deadline - time.monotonic()))
            )
            if answered.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(min(0.25, max(0, deadline - time.monotonic())))

    raise TimeoutError(f"the engine did not answer /alive within {timeout} seconds")


async def _lock_initial_start(db: AsyncSession, conversation_id: str) -> SandboxInstance | None:
    row = await db.scalar(
        select(Conversation.id).where(Conversation.id == conversation_id, Conversation.is_deleted.is_(False)).with_for_update()
    )
    if row is None:
        return None
    return await db.scalar(
        select(SandboxInstance)
        .where(
            SandboxInstance.conversation_id == conversation_id,
            SandboxInstance.state == InstanceState.CREATING.value,
            SandboxInstance.image_digest.is_(None),
        )
        .with_for_update()
    )


async def _abandon(db: AsyncSession, driver: SandboxDriver, conversation_id: str, reason: str) -> None:
    await db.rollback()
    instance = await _lock_initial_start(db, conversation_id)
    if instance is None:
        await db.rollback()
        return
    try:
        await driver.stop(conversation_id)
    except Exception:
        logger.exception("could not stop the container of the failed conversation %s", conversation_id)
        instance.state = InstanceState.STOPPING.value
        instance.key_generation += 1
    else:
        instance.state = InstanceState.FAILED.value

    await db.execute(
        update(Conversation).where(Conversation.id == conversation_id).values(is_deleted=True, deleted_at=datetime.now(UTC))
    )
    record(
        db, EventKind.START_FAILED, conversation_id=conversation_id, instance_id=instance.id, operation="create", reason=reason
    )
    await db.commit()


def _skill_for_engine(item: Materialized) -> dict[str, str | bool]:
    """A skill as the engine takes it; where its files are is added to the body, since the engine writes SKILL.md only."""
    skill = item.skill
    body = skill.content
    if item.directory is not None:
        body += f"\n\nThe files of this skill are in {item.directory}; run its scripts by their full path there."

    return {
        "name": skill.name,
        "description": skill.description or skill.name,
        "content": body,
        "is_agentskills_format": True,
    }


def _skill_record(item: Materialized) -> dict[str, str | int]:
    """What the conversation remembers of a skill it started with: which version, never the content."""
    skill = item.skill

    return {
        "name": skill.name,
        "skill_id": skill.skill_id,
        "version_id": skill.version_id,
        "scope": skill.scope,
        "hash": skill.content_hash,
    }


async def create(
    db: AsyncSession,
    user_id: int,
    payload: ConversationCreate,
    *,
    driver: SandboxDriver,
    config: Provisioning,
    client: httpx.AsyncClient,
    interactive: bool = False,
    scheduled: bool = False,
) -> str:
    """Start the conversation and answer its id once its engine has created it.

    Raises:
        NoModelCredentialError: The caller has no key for the adapter and no default is set.
        SandboxLimitReachedError: The host or the caller already runs as many sandboxes as allowed.
        SandboxStartFailedError: The container or its engine did not come up; nothing is left behind.
    """
    # A full reservation rolls back the routing lock. Resolve *all* launch inputs again
    # after reclaiming a slot, as a route, grant or profile may have changed meanwhile.
    max_scheduled = min(config.max_live, max(1, config.max_live // 2)) if scheduled else None
    for attempt in range(2):
        await lock_routing(db)
        selected = await choose(db, user_id)
        if selected is None:
            raise NoModelCredentialError()
        if payload.acp_effort is not None and not any(
            option["value"] == payload.acp_effort
            for option in (selected.route.tested_effort or {}).get("available_efforts", [])
        ):
            raise ReasoningEffortUnavailableError()
        kind = selected.executor.id
        chosen = credential(selected.provider, selected.route.model, config.master_key)
        secrets = selected.executor.build(chosen)
        chosen_profile = await SandboxProfileService().choose(db, payload.sandbox_profile_id, config.image)
        selected_skills = await resolve_skills(db, user_id, payload.skill_selections)
        servers = await resolve_for_session(db, user_id, kind, config.master_key, payload.mcp_selections)
        reservation = await reserve(
            db,
            user_id,
            payload,
            max_live=config.max_live,
            max_per_user=config.max_per_user,
            identity=Identity(agent_kind=kind, model=chosen.model, snapshot=selected.snapshot()),
            profile_id=chosen_profile.profile_id,
            max_scheduled=max_scheduled,
        )
        if reservation.conversation_id is not None:
            conversation_id = reservation.conversation_id
            break
        # Background work never displaces an interactive sandbox. It has a separate
        # ceiling, under the same reservation lock, in addition to the two normal limits.
        if (
            scheduled
            or attempt
            or not await make_room(
                db,
                user_id=user_id,
                max_live=config.max_live,
                max_per_user=config.max_per_user,
                driver=driver,
                check=EngineCheck(client=client, master_key=config.master_key),
            )
        ):
            raise SandboxLimitReachedError()
    else:  # pragma: no cover - the final reservation returns or raises
        raise SandboxLimitReachedError()

    own_dir = user_dir(config.data_dir, user_id)

    instance = await _lock_initial_start(db, conversation_id)
    if instance is None:
        await db.rollback()
        raise SandboxStartFailedError()

    warming: asyncio.Task[bool] | None = None
    try:
        schedules = interactive and bool(settings.SANDBOX_PLATFORM_API_URL)
        if schedules:
            name = agent_tools.NAME
            while name in servers.mcp_config:
                name += "-platform"
            servers.mcp_config[name] = agent_tools.connection(
                settings.SANDBOX_PLATFORM_API_URL, config.master_key, conversation_id
            )
        placed = await materialize(db, config.data_dir, selected_skills)
        skills = [_skill_for_engine(item) for item in placed]
        load_memory = memory_enabled(own_dir)
        memory_dir = own_dir / "memory" if load_memory else None
        dirs = session_dirs(config.data_dir, conversation_id)
        prepare(dirs, memory_dir)
        ceilings = await limits(db, user_id)
        spec = launch_spec(
            conversation_id=conversation_id,
            image=chosen_profile.image,
            dirs=dirs,
            master_key=config.master_key,
            key_generation=0,
            memory=memory_dir,
            skill_dirs=tuple(item.directory for item in placed if item.directory is not None),
            cpu_millicores=effective(
                chosen_profile.cpu_millicores,
                ceilings.cpu_millicores,
                LaunchSpec.cpu_millicores,
                host=config.host_cpu_millicores,
            ),
            memory_mib=effective(
                chosen_profile.memory_mib, ceilings.memory_mib, LaunchSpec.memory_mib, host=config.host_memory_mib
            ),
            pids_limit=effective(chosen_profile.pids_limit, ceilings.pids_limit, LaunchSpec.pids_limit),
            environment=chosen_profile.environment,
        )
        running = await driver.launch(spec)
        key = session_key(config.master_key, conversation_id, 0)
        await wait_alive(client, running.endpoint, key, config.alive_timeout_seconds)
        # Reservation committed before starting Docker. Do not hand credentials to the
        # engine if the newly reserved pin was revoked while the container was booting.
        await lock_routing(db)
        if not await pin_available(db, conversation_id):
            raise NoModelCredentialError()
        created = await client.post(
            f"{running.endpoint}/api/conversations",
            headers={"x-session-api-key": key},
            json=engine_request(
                conversation_id=conversation_id,
                agent_kind=kind,
                model=chosen.model,
                tags=payload.tags,
                secrets=secrets,
                memory=load_memory,
                mcp_config=servers.mcp_config,
                skills=skills,
            ),
            timeout=config.alive_timeout_seconds,
        )
        if created.status_code != ENGINE_CREATED:
            raise RuntimeError(f"the engine answered {created.status_code} to the create request")

        if payload.acp_effort is not None:
            await _apply_initial_effort(
                client, running.endpoint, key, conversation_id, config.alive_timeout_seconds, payload.acp_effort
            )
        else:
            warming = asyncio.create_task(warm_up(client, running.endpoint, key, conversation_id, config.alive_timeout_seconds))

        now = datetime.now(UTC)
        instance.state = InstanceState.RUNNING.value
        instance.endpoint = running.endpoint
        instance.container_id = running.container_id
        instance.image_digest = running.image_digest
        instance.memory_mib = spec.memory_mib
        instance.cpu_millicores = spec.cpu_millicores
        instance.pids_limit = spec.pids_limit
        instance.started_at = instance.last_active_at = now
        await db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                model=chosen.model,
                last_active_at=now,
                injected={
                    **({"scheduled": True} if scheduled else {}),
                    "schedule_tools": schedules,
                    "sandbox": {
                        "cpu_millicores": spec.cpu_millicores,
                        "memory_mib": spec.memory_mib,
                        "pids_limit": spec.pids_limit,
                        "memory": load_memory,
                        "skill_versions": [item.skill.version_id for item in placed if item.directory is not None],
                        "environment": seal(config.master_key, json.dumps(chosen_profile.environment or {})),
                    },
                    "mcp": servers.injected,
                    "mcp_skipped": servers.skipped,
                    "skills": [_skill_record(item) for item in placed],
                },
            )
        )
        record(db, EventKind.CREATED, conversation_id=conversation_id, instance_id=instance.id)
        await db.commit()
        if warming is not None:
            await warming
    except Exception as error:
        if warming is not None:
            warming.cancel()
        logger.warning("starting conversation %s failed: %s", conversation_id, type(error).__name__)
        await _abandon(db, driver, conversation_id, type(error).__name__)
        if isinstance(error, (NoModelCredentialError, ReasoningEffortUnavailableError, SandboxStartFailedError)):
            raise
        raise SandboxStartFailedError() from error

    return conversation_id
