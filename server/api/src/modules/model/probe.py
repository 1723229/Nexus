"""Run adapter discovery and model probes inside a short-lived sandbox, without user data or skills."""

import asyncio
import secrets
import uuid
from contextlib import asynccontextmanager
from typing import cast

import httpx
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import settings
from ..conversation.creation import wait_alive
from ..conversation.launch import engine_request
from ..conversation.runtime import get_driver
from ..gateway.keys import secret_key, session_key
from ..sandbox.launch import LaunchSpec
from ..sandbox.profile_service import SandboxProfileService
from .adapters import Adapter
from .resolver import Credential
from .routing_schemas import EffortSettings

PROBE_SLOTS = (7265020, 7265021)


@asynccontextmanager
async def sandbox(db: AsyncSession):
    # Hold one cluster-wide slot and a per-container lease until cleanup. A worker
    # crash releases both, allowing the normal orphan reconciler to remove it.
    for slot in PROBE_SLOTS:
        if await db.scalar(select(func.pg_try_advisory_xact_lock(slot))):
            break
    else:
        raise HTTPException(429, "Another model test is in progress. Retry shortly.")
    driver = get_driver()
    identifier = str(uuid.uuid4())
    await db.execute(select(func.pg_advisory_xact_lock(7265022, func.hashtext(identifier))))
    key = session_key(settings.SECRET_KEY, identifier, 0)
    profile = await SandboxProfileService().choose(db, None, settings.SANDBOX_IMAGE)
    spec = LaunchSpec(
        conversation_id=identifier,
        image=profile.image,
        environment={
            "NEXUS_MODEL_PROBE": "1",
            "NEXUS_SESSION_API_KEYS_0": key,
            "NEXUS_SECRET_KEY": secret_key(settings.SECRET_KEY, identifier),
            "NEXUS_CONVERSATIONS_PATH": "/tmp/model-check/conversations",
            "NEXUS_PERSISTENCE_DIR": "/tmp/model-check/state",
        },
    )
    try:
        async with asyncio.timeout(180):
            running = await driver.launch(spec)
            async with httpx.AsyncClient(base_url=running.endpoint, headers={"x-session-api-key": key}, timeout=60) as client:
                await wait_alive(client, running.endpoint, key, 60)
                yield client, identifier
    except (httpx.HTTPError, TimeoutError, ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(422, "The sandbox could not verify this configuration.") from exc
    finally:
        await driver.stop(identifier)


async def catalog(db: AsyncSession, protocol: str, cred: Credential) -> list[str]:
    async with sandbox(db) as (client, _):
        response = await client.post(
            "/api/llm/provider-catalog",
            json={
                "protocol": protocol,
                "base_url": cred.base_url,
                "api_key": cred.api_key,
            },
        )
        response.raise_for_status()
        return cast(list[str], response.json()["models"])


async def probe(db: AsyncSession, adapter: Adapter, cred: Credential) -> dict:
    async with sandbox(db) as (client, identifier):
        body = engine_request(
            conversation_id=identifier, agent_kind=adapter.id, model=cred.model, tags={}, secrets=adapter.build(cred)
        )
        body["workspace"] = {"working_dir": "/home/agent"}
        created = await client.post("/api/conversations", json=body)
        created.raise_for_status()
        marker = secrets.token_hex(16)
        prompt = f"Write exactly {marker} into /home/agent/probe-result.txt using a native tool. Then reply DONE."
        path = f"/api/conversations/{identifier}"
        sent = await client.post(
            f"{path}/events", json={"role": "user", "content": [{"type": "text", "text": prompt}], "run": True}
        )
        sent.raise_for_status()
        while True:
            info = await client.get(path)
            info.raise_for_status()
            state = info.json()
            status = state.get("execution_status")
            if status == "finished":
                if state.get("current_model_id") != cred.model:
                    raise HTTPException(422, "The sandbox did not confirm the requested model.")
                break
            if status in {"error", "stuck", "paused", "waiting_for_confirmation"}:
                raise HTTPException(422, "The model could not complete the native tool test.")
            await asyncio.sleep(1)
        proof = await client.get(f"{path}/workspace/probe-result.txt")
        if proof.status_code != 200 or proof.text.strip() != marker:
            raise HTTPException(422, "The native tool did not produce the expected result.")
        return EffortSettings.model_validate(state).model_dump()
