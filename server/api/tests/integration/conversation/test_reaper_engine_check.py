"""The reaper asks the engine before it stops a container: real Postgres and, where noted, a real container."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.conversation.creation import Provisioning, create
from src.modules.conversation.launch import session_dirs
from src.modules.conversation.reaper import Candidate, EngineCheck, candidates, reclaim, reclaim_idle
from src.modules.conversation.reservation import reserve
from src.modules.conversation.schemas import ConversationCreate
from src.modules.model.models import ModelEndpoint
from src.modules.model.sealing import seal
from src.modules.sandbox.models import InstanceState, SandboxInstance

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
MASTER = "reaper-check-master-key-of-at-least-32-bytes"
IDLE_FOR = timedelta(minutes=10)
NOTHING_LISTENS = "http://127.0.0.1:9"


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


@pytest_asyncio.fixture
async def check():
    async with httpx.AsyncClient(timeout=10) as client:
        yield EngineCheck(client=client, master_key=MASTER)


def _request() -> ConversationCreate:
    return ConversationCreate(tags={"acpserver": "claude-code"})


async def _instance(db: AsyncSession, identifier: str) -> SandboxInstance:
    found = await db.execute(
        select(SandboxInstance).where(SandboxInstance.conversation_id == identifier).execution_options(populate_existing=True)
    )

    return found.scalar_one()


async def test_an_engine_that_cannot_be_reached_keeps_its_sandbox(
    db_session: AsyncSession, test_user: dict, driver, check: EngineCheck
):
    identifier = await reserve(db_session, test_user["id"], _request(), max_live=50, max_per_user=50)
    await db_session.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == identifier)
        .values(
            state=InstanceState.RUNNING.value,
            endpoint=NOTHING_LISTENS,
            last_active_at=datetime.now(UTC) - timedelta(hours=1),
        )
    )
    await db_session.commit()
    [picked] = await candidates(db_session, idle_for=IDLE_FOR)

    assert await reclaim(db_session, picked, driver=driver, check=check) is False

    instance = await _instance(db_session, identifier)
    assert (instance.state, instance.key_generation) == (InstanceState.RUNNING.value, 0)
    assert instance.removed_at is None


async def test_a_candidate_with_no_address_keeps_its_sandbox(
    db_session: AsyncSession, test_user: dict, driver, check: EngineCheck
):
    identifier = await reserve(db_session, test_user["id"], _request(), max_live=50, max_per_user=50)
    await db_session.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == identifier)
        .values(state=InstanceState.RUNNING.value, endpoint=None, last_active_at=datetime.now(UTC) - timedelta(hours=1))
    )
    await db_session.commit()
    [picked] = await candidates(db_session, idle_for=IDLE_FOR)
    assert picked.endpoint is None

    assert await reclaim(db_session, picked, driver=driver, check=check) is False
    assert (await _instance(db_session, identifier)).state == InstanceState.RUNNING.value


async def test_a_candidate_is_refused_when_the_key_does_not_match_the_engine(
    db_session: AsyncSession, test_user: dict, daemon: docker.DockerClient, driver, check: EngineCheck, tmp_path
):
    db_session.add(
        ModelEndpoint(
            agent_kind="claude-code",
            name="placeholder",
            base_url="http://127.0.0.1:9",
            api_key_ciphertext=seal(MASTER, "not-a-real-key"),
            created_by=test_user["id"],
            default_model="placeholder-model",
            is_default=True,
        )
    )
    await db_session.commit()
    config = Provisioning(image=IMAGE, data_dir=str(tmp_path), master_key=MASTER, max_live=50, max_per_user=50)
    async with httpx.AsyncClient(timeout=30) as client:
        identifier = await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)
    instance = await _instance(db_session, identifier)
    assert instance.endpoint is not None
    wrong_generation = Candidate(identifier, instance.lease_generation, instance.key_generation + 5, instance.endpoint)

    assert await reclaim(db_session, wrong_generation, driver=driver, check=check) is False

    assert daemon.containers.get(driver.container_name(identifier)).status == "running"
    assert (await _instance(db_session, identifier)).state == InstanceState.RUNNING.value


async def test_an_idle_conversation_the_engine_confirms_is_reclaimed_and_its_directories_stay(
    db_session: AsyncSession, test_user: dict, daemon: docker.DockerClient, driver, check: EngineCheck, tmp_path
):
    db_session.add(
        ModelEndpoint(
            agent_kind="claude-code",
            name="placeholder",
            base_url="http://127.0.0.1:9",
            api_key_ciphertext=seal(MASTER, "not-a-real-key"),
            created_by=test_user["id"],
            default_model="placeholder-model",
            is_default=True,
        )
    )
    await db_session.commit()
    config = Provisioning(image=IMAGE, data_dir=str(tmp_path), master_key=MASTER, max_live=50, max_per_user=50)
    async with httpx.AsyncClient(timeout=30) as client:
        identifier = await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)
    assert daemon.containers.get(driver.container_name(identifier)).status == "running"
    await db_session.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == identifier)
        .values(last_active_at=datetime.now(UTC) - timedelta(hours=1))
    )
    await db_session.commit()

    assert await reclaim_idle(db_session, driver=driver, idle_for=IDLE_FOR, check=check) == 1

    with pytest.raises(NotFound):
        daemon.containers.get(driver.container_name(identifier))
    instance = await _instance(db_session, identifier)
    assert instance.state == InstanceState.REMOVED.value
    assert instance.key_generation == 1
    assert session_dirs(str(tmp_path), identifier).workspace.is_dir()
