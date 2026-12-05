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
from ..model.defaults import UnreadableEndpointError, default_credential
from ..model.personal import (
    UnreadableSecretsError,
    credential_from,
    memory_enabled,
    model_from,
    personal_key,
    read_secrets,
    user_dir,
)
from ..model.resolver import NoCredentialError, resolve
from ..model.sealing import seal
from ..sandbox.driver import SandboxDriver
from ..sandbox.launch import LaunchSpec
from ..sandbox.models import InstanceState, SandboxInstance
from ..sandbox.profile_service import SandboxProfileService
from ..schedule import agent_tools
from ..skill.materialize import Materialized, materialize
from ..skill.service import resolve_for_session as resolve_skills
from .exceptions import (
    NoModelCredentialError,
    PersonalCredentialsUnreadableError,
    PlatformCredentialsUnreadableError,
    SandboxStartFailedError,
)
from .launch import engine_request, launch_spec, prepare, project_memory_dir, session_dirs
from .models import Conversation
from .reservation import reserve
from .schemas import ConversationCreate

logger = logging.getLogger(__name__)

ENGINE_CREATED = 201


@dataclass(frozen=True)
class Provisioning:
    """What starting a container needs that does not come from the request."""

    image: str
    data_dir: str
    master_key: str
    max_live: int
    max_per_user: int
    alive_timeout_seconds: float = 90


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


async def _abandon(db: AsyncSession, driver: SandboxDriver, conversation_id: str) -> None:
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
    await db.commit()


def capped(requested: int | None, ceiling: int, default: int) -> int:
    """A profile's limit, held to the host's ceiling when one is set (0 means none)."""
    value = default if requested is None else requested
    return min(value, ceiling) if ceiling > 0 else value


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
) -> str:
    """Start the conversation and answer its id once its engine has created it.

    Raises:
        NoModelCredentialError: The caller has no key for the adapter and no default is set.
        PersonalCredentialsUnreadableError: The caller's saved key was sealed under another secret key.
        PlatformCredentialsUnreadableError: The default key was sealed under another secret key.
        SandboxLimitReachedError: The host or the caller already runs as many sandboxes as allowed.
        SandboxStartFailedError: The container or its engine did not come up; nothing is left behind.
    """
    kind = payload.agent_kind
    own_dir = user_dir(config.data_dir, user_id)
    try:
        own = credential_from(kind, read_secrets(own_dir, personal_key(config.master_key, user_id)), model_from(own_dir, kind))
    except UnreadableSecretsError as error:
        raise PersonalCredentialsUnreadableError() from error
    try:
        default = await default_credential(db, kind, config.master_key)
    except UnreadableEndpointError as error:
        raise PlatformCredentialsUnreadableError() from error
    try:
        chosen = resolve(kind, own, default)
    except NoCredentialError as error:
        raise NoModelCredentialError() from error

    chosen_profile = await SandboxProfileService().choose(db, payload.sandbox_profile_id, config.image)
    conversation_id = await reserve(
        db,
        user_id,
        payload,
        max_live=config.max_live,
        max_per_user=config.max_per_user,
        profile_id=chosen_profile.profile_id,
    )

    instance = await _lock_initial_start(db, conversation_id)
    if instance is None:
        await db.rollback()
        raise SandboxStartFailedError()

    try:
        servers = await resolve_for_session(db, user_id, kind, config.master_key)
        schedules = interactive and payload.project_id is None and bool(settings.SANDBOX_PLATFORM_API_URL)
        if schedules:
            name = agent_tools.NAME
            while name in servers.mcp_config:
                name += "-platform"
            servers.mcp_config[name] = agent_tools.connection(
                settings.SANDBOX_PLATFORM_API_URL, config.master_key, conversation_id
            )
        placed = await materialize(db, config.data_dir, await resolve_skills(db, user_id))
        skills = [_skill_for_engine(item) for item in placed]
        load_memory = memory_enabled(own_dir)
        memory_dir = own_dir / "memory" if load_memory and payload.project_id is None else None
        project_memory = (
            project_memory_dir(config.data_dir, payload.project_id) if load_memory and payload.project_id is not None else None
        )
        dirs = session_dirs(config.data_dir, conversation_id)
        prepare(dirs, memory_dir, project_memory)
        spec = launch_spec(
            conversation_id=conversation_id,
            image=chosen_profile.image,
            dirs=dirs,
            master_key=config.master_key,
            key_generation=0,
            memory=memory_dir,
            project_memory=project_memory,
            skill_dirs=tuple(item.directory for item in placed if item.directory is not None),
            cpu_millicores=capped(
                chosen_profile.cpu_millicores, settings.SANDBOX_HOST_MAX_CPU_MILLICORES, LaunchSpec.cpu_millicores
            ),
            memory_mib=capped(chosen_profile.memory_mib, settings.SANDBOX_HOST_MAX_MEMORY_MIB, LaunchSpec.memory_mib),
            pids_limit=chosen_profile.pids_limit,
            environment=chosen_profile.environment,
        )
        running = await driver.launch(spec)
        key = session_key(config.master_key, conversation_id, 0)
        await wait_alive(client, running.endpoint, key, config.alive_timeout_seconds)
        created = await client.post(
            f"{running.endpoint}/api/conversations",
            headers={"x-session-api-key": key},
            json=engine_request(
                conversation_id=conversation_id,
                agent_kind=kind,
                model=chosen.model,
                tags=payload.tags,
                secrets=chosen.secrets,
                memory=load_memory,
                mcp_config=servers.mcp_config,
                skills=skills,
            ),
            timeout=config.alive_timeout_seconds,
        )
        if created.status_code != ENGINE_CREATED:
            raise RuntimeError(f"the engine answered {created.status_code} to the create request")

        now = datetime.now(UTC)
        instance.state = InstanceState.RUNNING.value
        instance.endpoint = running.endpoint
        instance.container_id = running.container_id
        instance.image_digest = running.image_digest
        instance.started_at = instance.last_active_at = now
        await db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                model=chosen.model,
                last_active_at=now,
                injected={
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
        await db.commit()
    except Exception as error:
        logger.warning("starting conversation %s failed: %s", conversation_id, type(error).__name__)
        await _abandon(db, driver, conversation_id)
        raise SandboxStartFailedError() from error

    return conversation_id
