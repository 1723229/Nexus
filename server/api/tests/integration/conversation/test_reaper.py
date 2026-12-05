"""Reclaiming idle sandboxes, decided on a real Postgres and, once, a real container."""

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
from src.modules.conversation.models import Conversation
from src.modules.conversation.reaper import candidates, reclaim, reclaim_idle
from src.modules.conversation.recovery import ensure_runtime
from src.modules.conversation.reservation import reserve
from src.modules.conversation.schemas import ConversationCreate
from src.modules.gateway.instance import acquire
from src.modules.gateway.keys import session_key
from src.modules.model.models import ModelEndpoint
from src.modules.model.sealing import seal
from src.modules.sandbox.models import InstanceState, SandboxInstance

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
MASTER = "reaper-test-master-key-of-at-least-32-bytes"
IDLE_FOR = timedelta(minutes=10)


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


def _request() -> ConversationCreate:
    return ConversationCreate(tags={"acpserver": "claude-code"})


async def _running(db: AsyncSession, user: int, *, idle_minutes: int = 30, status: str = "idle") -> str:
    """A conversation whose instance runs at an address nothing listens on and was last used some minutes ago."""
    identifier = await reserve(db, user, _request(), max_live=50, max_per_user=50)
    await db.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == identifier)
        .values(
            state=InstanceState.RUNNING.value,
            endpoint="http://127.0.0.1:9",
            last_active_at=datetime.now(UTC) - timedelta(minutes=idle_minutes),
        )
    )
    await db.execute(update(Conversation).where(Conversation.id == identifier).values(execution_status=status))
    await db.commit()

    return identifier


async def _instance(db: AsyncSession, identifier: str) -> SandboxInstance:
    found = await db.execute(
        select(SandboxInstance).where(SandboxInstance.conversation_id == identifier).execution_options(populate_existing=True)
    )

    return found.scalar_one()


async def _picked(db: AsyncSession) -> list[str]:
    return [candidate.conversation_id for candidate in await candidates(db, idle_for=IDLE_FOR)]


async def test_an_idle_running_sandbox_is_picked_with_the_lease_generation_it_has(
    db_session: AsyncSession, test_user: dict, driver
):
    identifier = await _running(db_session, test_user["id"])

    picked = await candidates(db_session, idle_for=IDLE_FOR)

    assert [(candidate.conversation_id, candidate.lease_generation) for candidate in picked] == [(identifier, 0)]


async def test_a_sandbox_used_within_the_threshold_is_not_picked(db_session: AsyncSession, test_user: dict, driver):
    await _running(db_session, test_user["id"], idle_minutes=2)

    assert await _picked(db_session) == []


@pytest.mark.parametrize(
    ("status", "picked"),
    [
        ("idle", True),
        ("paused", True),
        ("finished", True),
        ("error", True),
        ("running", False),
        ("waiting_for_confirmation", False),
    ],
)
async def test_only_a_conversation_doing_nothing_loses_its_sandbox(
    db_session: AsyncSession, test_user: dict, driver, status, picked
):
    identifier = await _running(db_session, test_user["id"], status=status)

    assert (identifier in await _picked(db_session)) is picked


async def test_an_instance_that_is_not_running_is_not_picked(db_session: AsyncSession, test_user: dict, driver):
    identifier = await reserve(db_session, test_user["id"], _request(), max_live=50, max_per_user=50)
    await db_session.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == identifier)
        .values(last_active_at=datetime.now(UTC) - timedelta(hours=2))
    )
    await db_session.commit()

    assert (await _instance(db_session, identifier)).state == InstanceState.CREATING.value
    assert await _picked(db_session) == []


async def test_the_longest_idle_comes_first(db_session: AsyncSession, test_user: dict, driver):
    recent = await _running(db_session, test_user["id"], idle_minutes=30)
    oldest = await _running(db_session, test_user["id"], idle_minutes=90)

    assert await _picked(db_session) == [oldest, recent]


async def test_a_sandbox_never_used_counts_from_when_it_was_made(db_session: AsyncSession, test_user: dict, driver):
    identifier = await reserve(db_session, test_user["id"], _request(), max_live=50, max_per_user=50)
    await db_session.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == identifier)
        .values(state=InstanceState.RUNNING.value, endpoint="http://127.0.0.1:9", last_active_at=None, started_at=None)
    )
    await db_session.commit()

    assert await _picked(db_session) == []
    later = datetime.now(UTC) + timedelta(hours=1)
    assert [c.conversation_id for c in await candidates(db_session, idle_for=IDLE_FOR, now=later)] == [identifier]


async def test_reclaiming_takes_the_sandbox_and_the_key_stops_working(db_session: AsyncSession, test_user: dict, driver):
    identifier = await _running(db_session, test_user["id"])
    [picked] = await candidates(db_session, idle_for=IDLE_FOR)

    assert await reclaim(db_session, picked, driver=driver) is True

    instance = await _instance(db_session, identifier)
    assert instance.state == InstanceState.REMOVED.value
    assert instance.removed_at is not None
    assert instance.key_generation == 1
    assert await acquire(db_session, identifier) is None
    assert await reclaim(db_session, picked, driver=driver) is False


async def test_a_request_that_arrives_after_the_pick_keeps_the_sandbox(db_session: AsyncSession, test_user: dict, driver):
    identifier = await _running(db_session, test_user["id"])
    [picked] = await candidates(db_session, idle_for=IDLE_FOR)

    assert await acquire(db_session, identifier) is not None

    assert await reclaim(db_session, picked, driver=driver) is False
    instance = await _instance(db_session, identifier)
    assert (instance.state, instance.key_generation) == (InstanceState.RUNNING.value, 0)
    assert instance.lease_generation == 1


async def test_reclaiming_all_takes_the_unused_and_leaves_the_rest(db_session: AsyncSession, test_user: dict, driver):
    idle = await _running(db_session, test_user["id"], idle_minutes=45)
    busy = await _running(db_session, test_user["id"], idle_minutes=45, status="running")
    fresh = await _running(db_session, test_user["id"], idle_minutes=1)

    assert await reclaim_idle(db_session, driver=driver, idle_for=IDLE_FOR) == 1

    assert (await _instance(db_session, idle)).state == InstanceState.REMOVED.value
    assert (await _instance(db_session, busy)).state == InstanceState.RUNNING.value
    assert (await _instance(db_session, fresh)).state == InstanceState.RUNNING.value
    assert await reclaim_idle(db_session, driver=driver, idle_for=IDLE_FOR) == 0


async def test_reclaiming_stops_the_real_container_and_keeps_the_directories(
    db_session: AsyncSession, test_user: dict, daemon: docker.DockerClient, driver, tmp_path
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
        first = await _instance(db_session, identifier)
        path = f"/api/conversations/{identifier}"
        response = await client.post(
            f"{first.endpoint}{path}/events",
            headers={"x-session-api-key": session_key(MASTER, identifier, first.key_generation)},
            json={"role": "user", "content": [{"type": "text", "text": "before idle reclaim"}], "run": False},
        )
        assert response.is_success
    assert daemon.containers.get(driver.container_name(identifier)).status == "running"
    await db_session.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == identifier)
        .values(last_active_at=datetime.now(UTC) - timedelta(hours=1))
    )
    await db_session.commit()

    assert await reclaim_idle(db_session, driver=driver, idle_for=IDLE_FOR) == 1

    with pytest.raises(NotFound):
        daemon.containers.get(driver.container_name(identifier))
    assert (await _instance(db_session, identifier)).state == InstanceState.REMOVED.value
    assert session_dirs(str(tmp_path), identifier).workspace.is_dir()
    async with httpx.AsyncClient(timeout=30) as client:
        await ensure_runtime(db_session, identifier, test_user["id"], driver=driver, config=config, client=client)
        target = await acquire(db_session, identifier)
        assert target is not None and target.key_generation > first.key_generation
        history = await client.get(
            f"{target.endpoint}{path}/events/search",
            headers={"x-session-api-key": session_key(MASTER, identifier, target.key_generation)},
        )
        assert history.status_code == 200 and "before idle reclaim" in history.text
