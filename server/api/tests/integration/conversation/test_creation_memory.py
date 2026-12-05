"""A user's persistent memory switch reaches the engine of the conversation they start, in a real container."""

import os
from pathlib import Path
from typing import Any
from uuid import uuid4

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from nexus.agent_server.persistence.store import FileSettingsStore
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.conversation.creation import Provisioning, create
from src.modules.conversation.launch import session_dirs
from src.modules.conversation.schemas import ConversationCreate
from src.modules.gateway.keys import session_key
from src.modules.model.models import ModelEndpoint
from src.modules.model.personal import user_dir
from src.modules.model.sealing import seal
from src.modules.sandbox.models import SandboxInstance

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
MASTER = "creation-memory-master-key-of-at-least-32-bytes"


@pytest.fixture(scope="module")
def daemon() -> docker.DockerClient:
    reason = unavailable()
    if reason is not None:
        pytest.fail(f"the Docker daemon cannot be used: {reason}")

    client = docker.from_env()
    try:
        client.images.get(IMAGE)
    except ImageNotFound:
        pytest.fail(f"{IMAGE} is not built on this host; run sandbox/build.sh from the repository root")

    return client


@pytest_asyncio.fixture
async def driver(daemon: docker.DockerClient):
    deployment = f"test-conversation-{uuid4().hex}"
    yield DockerSandboxDriver(deployment=deployment, client=daemon)

    for container in daemon.containers.list(all=True, sparse=True, filters={"label": f"nexus.deployment={deployment}"}):
        try:
            container.remove(force=True)
        except NotFound:
            pass


async def _default_endpoint(db: AsyncSession, user: int) -> None:
    db.add(
        ModelEndpoint(
            agent_kind="claude-code",
            name="placeholder",
            base_url="http://127.0.0.1:9",
            api_key_ciphertext=seal(MASTER, "not-a-real-key"),
            created_by=user,
            default_model="placeholder-model",
            is_default=True,
        )
    )
    await db.commit()


def _write_memory_switch(directory: Path, on: bool) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    diff: dict[str, Any] = {"agent_kind": "acp", "acp_server": "claude-code", "agent_context": {"load_memory": on}}

    def apply(settings: Any) -> Any:
        settings.update({"agent_settings_diff": diff})

        return settings

    FileSettingsStore(directory).update(apply)


@pytest.mark.parametrize("on", [True, False])
async def test_the_engine_holds_the_switch_the_user_set(
    db_session: AsyncSession, test_user: dict, driver, tmp_path: Path, on: bool
):
    await _default_endpoint(db_session, test_user["id"])
    _write_memory_switch(user_dir(str(tmp_path), test_user["id"]), on)
    config = Provisioning(image=IMAGE, data_dir=str(tmp_path), master_key=MASTER, max_live=50, max_per_user=50)

    async with httpx.AsyncClient(timeout=30) as client:
        conversation_id = await create(
            db_session,
            test_user["id"],
            ConversationCreate(tags={"acpserver": "claude-code"}),
            driver=driver,
            config=config,
            client=client,
        )
        instance = (
            await db_session.execute(select(SandboxInstance).where(SandboxInstance.conversation_id == conversation_id))
        ).scalar_one()
        known = await client.get(
            f"{instance.endpoint}/api/conversations/{conversation_id}",
            headers={"x-session-api-key": session_key(MASTER, conversation_id, 0)},
        )

    assert known.status_code == 200, known.text[:300]
    agent = known.json().get("agent") or {}
    context = agent.get("agent_context") or {}
    assert bool(context.get("load_memory")) is on, str(sorted(agent.keys()))


async def _create_with_memory_file(
    db_session: AsyncSession, test_user: dict, driver, tmp_path: Path, on: bool
) -> tuple[str, Path]:
    await _default_endpoint(db_session, test_user["id"])
    home = user_dir(str(tmp_path), test_user["id"])
    _write_memory_switch(home, on)
    memory = home / "memory"
    memory.mkdir(parents=True, exist_ok=True)
    (memory / "MEMORY.md").write_text("remembered-token-41\n")
    config = Provisioning(image=IMAGE, data_dir=str(tmp_path), master_key=MASTER, max_live=50, max_per_user=50)

    async with httpx.AsyncClient(timeout=30) as client:
        conversation_id = await create(
            db_session,
            test_user["id"],
            ConversationCreate(tags={"acpserver": "claude-code"}),
            driver=driver,
            config=config,
            client=client,
        )

    return conversation_id, memory


async def test_the_users_memory_directory_is_the_one_the_engine_reads(
    db_session: AsyncSession, test_user: dict, driver, daemon: docker.DockerClient, tmp_path: Path
):
    conversation_id, memory = await _create_with_memory_file(db_session, test_user, driver, tmp_path, True)
    container = daemon.containers.get(driver.container_name(conversation_id))
    target = session_dirs(str(tmp_path), conversation_id).memory_mount

    seen = container.exec_run(["cat", f"{target}/MEMORY.md"])
    wrote = container.exec_run(["sh", "-c", f"echo written-in-container > {target}/note.md"])

    assert seen.exit_code == 0, seen.output[:300]
    assert "remembered-token-41" in seen.output.decode()
    assert wrote.exit_code == 0, wrote.output[:300]
    assert (memory / "note.md").read_text().strip() == "written-in-container"


async def test_with_the_switch_off_the_users_memory_is_not_in_the_container(
    db_session: AsyncSession, test_user: dict, driver, daemon: docker.DockerClient, tmp_path: Path
):
    conversation_id, _ = await _create_with_memory_file(db_session, test_user, driver, tmp_path, False)
    container = daemon.containers.get(driver.container_name(conversation_id))
    target = session_dirs(str(tmp_path), conversation_id).memory_mount

    seen = container.exec_run(["cat", f"{target}/MEMORY.md"])

    assert seen.exit_code != 0
    assert "remembered-token-41" not in seen.output.decode()
