"""The limits an administrator sets reach the sandboxes: the containers' real resource limits, who may start one, and the
periodic tasks. Each test starts real containers from the sandbox image and reads what Docker enforces."""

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
from src.modules.conversation.exceptions import SandboxLimitReachedError
from src.modules.conversation.models import Conversation
from src.modules.conversation.reaper import candidates
from src.modules.conversation.recovery import ensure_runtime
from src.modules.conversation.runtime import provisioning
from src.modules.conversation.schemas import ConversationCreate
from src.modules.sandbox.models import InstanceState, SandboxInstance, SandboxProfile, SandboxQuota
from src.modules.sandbox.quota import limits
from tests.model_routing import seed_selection

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
MASTER = "quota-consumers-master-key-of-at-least-32-bytes"
MIB = 1024 * 1024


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
    deployment = f"test-quota-{uuid4().hex}"
    yield DockerSandboxDriver(deployment=deployment, client=daemon)

    for container in daemon.containers.list(all=True, sparse=True, filters={"label": f"nexus.deployment={deployment}"}):
        try:
            container.remove(force=True)
        except NotFound:
            pass


def _config(tmp_path, **changes) -> Provisioning:
    values = {"image": IMAGE, "data_dir": str(tmp_path), "master_key": MASTER, "max_live": 50, "max_per_user": 50}
    return Provisioning(**{**values, **changes})


async def _model(db: AsyncSession, user: int) -> None:
    await seed_selection(db, user, MASTER, model="placeholder-model", key="not-a-real-key")


async def _profile(db: AsyncSession, admin: int, *, memory_mib: int, cpu_millicores: int, pids_limit: int) -> SandboxProfile:
    profile = SandboxProfile(
        name=f"p-{uuid4().hex[:8]}",
        created_by=admin,
        is_default=True,
        memory_mib=memory_mib,
        cpu_millicores=cpu_millicores,
        pids_limit=pids_limit,
    )
    profile.build_status = "ready"
    profile.image_tag = IMAGE
    profile.image_digest = IMAGE
    db.add(profile)
    await db.commit()

    return profile


def _enforced(daemon: docker.DockerClient, container_id: str) -> tuple[int, int, int]:
    """What Docker actually enforces on the container: memory in MiB, CPU in millicores, pids."""
    host = daemon.api.inspect_container(container_id)["HostConfig"]

    return host["Memory"] // MIB, host["NanoCpus"] // 1_000_000, host["PidsLimit"]


async def _instance(db: AsyncSession, conversation_id: str) -> SandboxInstance:
    found = await db.execute(
        select(SandboxInstance)
        .where(SandboxInstance.conversation_id == conversation_id)
        .execution_options(populate_existing=True)
    )

    return found.scalar_one()


async def test_the_platform_ceilings_hold_a_sandbox_below_what_its_profile_asks(
    db_session: AsyncSession, test_user: dict, driver, daemon, tmp_path
):
    db_session.add(SandboxQuota(scope="platform", memory_mib=700, cpu_millicores=600, pids_limit=100))
    await db_session.commit()
    await _model(db_session, test_user["id"])
    await _profile(db_session, test_user["id"], memory_mib=4096, cpu_millicores=3000, pids_limit=900)

    async with httpx.AsyncClient(timeout=60) as client:
        conversation_id = await create(
            db_session, test_user["id"], ConversationCreate(), driver=driver, config=_config(tmp_path), client=client
        )

    instance = await _instance(db_session, conversation_id)
    assert instance.container_id is not None
    assert _enforced(daemon, instance.container_id) == (700, 600, 100)


async def test_a_profile_that_asks_for_less_than_the_ceiling_keeps_what_it_asked(
    db_session: AsyncSession, test_user: dict, driver, daemon, tmp_path
):
    db_session.add(SandboxQuota(scope="platform", memory_mib=4096, cpu_millicores=4000, pids_limit=1000))
    await db_session.commit()
    await _model(db_session, test_user["id"])
    await _profile(db_session, test_user["id"], memory_mib=800, cpu_millicores=700, pids_limit=150)

    async with httpx.AsyncClient(timeout=60) as client:
        conversation_id = await create(
            db_session, test_user["id"], ConversationCreate(), driver=driver, config=_config(tmp_path), client=client
        )

    instance = await _instance(db_session, conversation_id)
    assert instance.container_id is not None
    assert _enforced(daemon, instance.container_id) == (800, 700, 150)


async def test_a_users_own_ceiling_replaces_the_platforms_for_that_user_only(
    db_session: AsyncSession, test_user: dict, test_user_2: dict, driver, daemon, tmp_path
):
    db_session.add(SandboxQuota(scope="platform", memory_mib=2000, cpu_millicores=1500, pids_limit=300))
    db_session.add(SandboxQuota(scope="user", user_id=test_user["id"], memory_mib=600, pids_limit=80))
    await db_session.commit()
    await _model(db_session, test_user["id"])
    await _model(db_session, test_user_2["id"])
    await _profile(db_session, test_user["id"], memory_mib=2048, cpu_millicores=1500, pids_limit=512)

    async with httpx.AsyncClient(timeout=60) as client:
        mine = await create(
            db_session, test_user["id"], ConversationCreate(), driver=driver, config=_config(tmp_path), client=client
        )
        theirs = await create(
            db_session, test_user_2["id"], ConversationCreate(), driver=driver, config=_config(tmp_path), client=client
        )

    mine_container = (await _instance(db_session, mine)).container_id
    theirs_container = (await _instance(db_session, theirs)).container_id
    assert mine_container is not None and theirs_container is not None
    assert _enforced(daemon, mine_container) == (600, 1500, 80)
    assert _enforced(daemon, theirs_container) == (2000, 1500, 300)


async def test_reopening_a_sandbox_takes_the_ceiling_as_it_is_now(
    db_session: AsyncSession, test_user: dict, driver, daemon, tmp_path
):
    """A ceiling lowered after a conversation started holds it the next time its sandbox comes back."""
    await _model(db_session, test_user["id"])
    await _profile(db_session, test_user["id"], memory_mib=1500, cpu_millicores=1200, pids_limit=400)
    config = _config(tmp_path)
    async with httpx.AsyncClient(timeout=60) as client:
        conversation_id = await create(
            db_session, test_user["id"], ConversationCreate(), driver=driver, config=config, client=client
        )
        first = (await _instance(db_session, conversation_id)).container_id
        assert first is not None
        assert _enforced(daemon, first) == (1500, 1200, 400)

        await driver.stop(conversation_id)
        await db_session.execute(
            update(SandboxInstance)
            .where(SandboxInstance.conversation_id == conversation_id)
            .values(state=InstanceState.REMOVED.value, removed_at=datetime.now(UTC))
        )
        db_session.add(SandboxQuota(scope="platform", memory_mib=900, cpu_millicores=500, pids_limit=120))
        await db_session.commit()

        await ensure_runtime(
            db_session,
            conversation_id,
            test_user["id"],
            driver=driver,
            config=await provisioning_for(db_session, test_user["id"], tmp_path),
            client=client,
        )

    reopened = (
        await db_session.scalars(
            select(SandboxInstance)
            .where(SandboxInstance.conversation_id == conversation_id, SandboxInstance.state == InstanceState.RUNNING.value)
            .execution_options(populate_existing=True)
        )
    ).one()
    assert reopened.container_id is not None
    assert _enforced(daemon, reopened.container_id) == (900, 500, 120)
    assert (reopened.memory_mib, reopened.cpu_millicores, reopened.pids_limit) == (900, 500, 120)


async def provisioning_for(db: AsyncSession, user_id: int, tmp_path) -> Provisioning:
    """The runtime's own factory, with the data directory and key of this test."""
    held = await provisioning(db, user_id)

    return Provisioning(
        image=IMAGE, data_dir=str(tmp_path), master_key=MASTER, max_live=held.max_live, max_per_user=held.max_per_user
    )


async def test_provisioning_reads_the_limits_set_in_the_table_at_the_moment_of_the_request(
    db_session: AsyncSession, test_user: dict
):
    db_session.add(SandboxQuota(scope="platform", max_live=1, max_per_user=4, planning_memory_mib=1, reserve_percent=0))
    await db_session.commit()

    first = await provisioning(db_session, test_user["id"])
    row = (await db_session.scalars(select(SandboxQuota))).one()
    row.max_live = 0
    row.max_per_user = 1
    await db_session.commit()
    second = await provisioning(db_session, test_user["id"])

    assert (first.max_live, first.max_per_user) == (1, 4)
    assert (second.max_live, second.max_per_user) == (0, 1)


async def test_a_user_whose_limit_is_zero_cannot_start_a_sandbox_and_nothing_is_left_behind(
    db_session: AsyncSession, test_user: dict, driver, daemon, tmp_path
):
    db_session.add(SandboxQuota(scope="platform", max_per_user=5))
    db_session.add(SandboxQuota(scope="user", user_id=test_user["id"], max_per_user=0))
    await db_session.commit()
    await _model(db_session, test_user["id"])
    config = _config(tmp_path, **{"max_per_user": (await provisioning(db_session, test_user["id"])).max_per_user})

    async with httpx.AsyncClient(timeout=60) as client:
        with pytest.raises(SandboxLimitReachedError):
            await create(db_session, test_user["id"], ConversationCreate(), driver=driver, config=config, client=client)

    assert await driver.conversations() == []
    assert not list(tmp_path.glob("sessions/*"))


async def test_the_idle_time_the_administrator_sets_decides_which_sandboxes_the_reaper_takes(
    db_session: AsyncSession, test_user: dict
):
    await _model(db_session, test_user["id"])
    conversation = Conversation(id=str(uuid4()), owner_id=test_user["id"], execution_status="idle")
    db_session.add(conversation)
    await db_session.flush()
    db_session.add(
        SandboxInstance(
            conversation_id=conversation.id,
            state="running",
            endpoint="http://x",
            last_active_at=datetime.now(UTC) - timedelta(minutes=30),
        )
    )
    await db_session.commit()
    db_session.add(SandboxQuota(scope="platform", idle_minutes=60))
    await db_session.commit()

    long_idle = timedelta(minutes=(await limits(db_session)).idle_minutes)
    assert await candidates(db_session, idle_for=long_idle) == []

    quota = (await db_session.scalars(select(SandboxQuota))).one()
    quota.idle_minutes = 10
    await db_session.commit()

    short_idle = timedelta(minutes=(await limits(db_session)).idle_minutes)
    assert [item.conversation_id for item in await candidates(db_session, idle_for=short_idle)] == [conversation.id]
