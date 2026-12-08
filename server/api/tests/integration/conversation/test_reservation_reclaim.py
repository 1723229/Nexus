"""A full host gives up an idle sandbox instead of refusing, decided on a real Postgres and real containers.

The creation and reopen paths both reserve a place. When the host is full they must ask the reaper to
give up the least recently used sandbox before answering 429, and must never take one that is busy or
held by an open request.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.conversation.creation import Provisioning, create
from src.modules.conversation.exceptions import NoModelCredentialError, SandboxLimitReachedError
from src.modules.conversation.launch import session_dirs
from src.modules.conversation.models import Conversation
from src.modules.conversation.recovery import ensure_runtime
from src.modules.conversation.schemas import ConversationCreate
from src.modules.model.models import ExecutionPolicy, ModelProvider
from src.modules.model.routing import lock, scope_key
from src.modules.sandbox.models import ACTIVE_STATES, InstanceState, SandboxEvent, SandboxInstance
from tests.model_routing import seed_selection

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
MASTER = "reclaim-test-master-key-of-at-least-32-bytes"
PLACEHOLDER_KEY = "not-a-real-key"
MODEL = "placeholder-model"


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


def _config(tmp_path, **changes) -> Provisioning:
    values = {"image": IMAGE, "data_dir": str(tmp_path), "master_key": MASTER, "max_live": 50, "max_per_user": 50}
    return Provisioning(**{**values, **changes})


def _request() -> ConversationCreate:
    return ConversationCreate()


async def _default_endpoint(db: AsyncSession, user: int) -> None:
    await seed_selection(db, user, MASTER, model=MODEL, key=PLACEHOLDER_KEY)


async def _age(
    db: AsyncSession,
    conversation_id: str,
    *,
    status: str = "idle",
    minutes: int = 30,
    lease_seconds: int | None = None,
) -> None:
    """Make a conversation look unused: last used minutes ago, in a status the reaper may take."""
    moment = datetime.now(UTC)
    lease = None if lease_seconds is None else moment + timedelta(seconds=lease_seconds)
    await db.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == conversation_id)
        .values(last_active_at=moment - timedelta(minutes=minutes), gateway_lease_until=lease)
    )
    await db.execute(update(Conversation).where(Conversation.id == conversation_id).values(execution_status=status))
    await db.commit()


async def _instance(db: AsyncSession, conversation_id: str) -> SandboxInstance:
    found = await db.execute(
        select(SandboxInstance)
        .where(SandboxInstance.conversation_id == conversation_id)
        .order_by(SandboxInstance.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )

    return found.scalar_one()


async def _active(db: AsyncSession) -> int:
    query = select(func.count()).select_from(SandboxInstance).where(SandboxInstance.state.in_(ACTIVE_STATES))

    return int((await db.execute(query)).scalar_one())


async def test_a_full_host_gives_up_an_idle_sandbox_instead_of_refusing(
    db_session: AsyncSession, test_user: dict, driver, tmp_path
):
    await _default_endpoint(db_session, test_user["id"])
    config = _config(tmp_path, max_live=1, max_per_user=1)

    async with httpx.AsyncClient(timeout=90) as client:
        first = await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)
        await _age(db_session, first)
        second = await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)

    assert second != first
    assert (await _instance(db_session, first)).state == InstanceState.REMOVED.value
    assert first not in await driver.conversations()
    assert second in await driver.conversations()
    assert await _active(db_session) == 1
    assert session_dirs(str(tmp_path), first).workspace.is_dir()
    event = await db_session.scalar(select(SandboxEvent).where(SandboxEvent.kind == "reclaimed_quota"))
    assert event is not None
    assert (event.conversation_id, event.instance_id, event.actor_type) == (
        first,
        (await _instance(db_session, first)).id,
        "system",
    )


async def test_lowering_limits_reclaims_enough_idle_sandboxes_in_one_request(
    db_session: AsyncSession, test_user: dict, test_user_2: dict, driver, tmp_path
):
    owner, other = test_user["id"], test_user_2["id"]
    await _default_endpoint(db_session, owner)
    await _default_endpoint(db_session, other)
    before = _config(tmp_path, max_live=5, max_per_user=3)
    after = _config(tmp_path, max_live=2, max_per_user=1)
    async with httpx.AsyncClient(timeout=90) as client:
        first = await create(db_session, owner, _request(), driver=driver, config=before, client=client)
        second = await create(db_session, owner, _request(), driver=driver, config=before, client=client)
        stranger = await create(db_session, other, _request(), driver=driver, config=before, client=client)
        made = await create(db_session, owner, _request(), driver=driver, config=after, client=client)

    assert set(await driver.conversations()) == {stranger, made}
    events = (await db_session.scalars(select(SandboxEvent).where(SandboxEvent.kind == "reclaimed_quota"))).all()
    assert {event.conversation_id for event in events} == {first, second}
    assert await _active(db_session) == 2


async def test_only_the_callers_busy_sandbox_counts_against_their_quota(
    db_session: AsyncSession, test_user: dict, test_user_2: dict, driver, tmp_path
):
    owner, other = test_user["id"], test_user_2["id"]
    await _default_endpoint(db_session, owner)
    await _default_endpoint(db_session, other)
    config = _config(tmp_path, max_live=5, max_per_user=1)

    async with httpx.AsyncClient(timeout=90) as client:
        busy = await create(db_session, owner, _request(), driver=driver, config=config, client=client)
        idle = await create(db_session, other, _request(), driver=driver, config=config, client=client)
        await _age(db_session, busy, status="running")
        await _age(db_session, idle)
        with pytest.raises(SandboxLimitReachedError):
            await create(db_session, owner, _request(), driver=driver, config=config, client=client)

    assert set(await driver.conversations()) == {busy, idle}
    assert await db_session.scalar(select(SandboxEvent).where(SandboxEvent.kind == "reclaimed_quota")) is None


async def test_a_host_whose_sandboxes_are_all_busy_still_refuses(db_session: AsyncSession, test_user: dict, driver, tmp_path):
    await _default_endpoint(db_session, test_user["id"])
    config = _config(tmp_path, max_live=1, max_per_user=1)

    async with httpx.AsyncClient(timeout=90) as client:
        first = await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)
        await _age(db_session, first, status="running")
        with pytest.raises(SandboxLimitReachedError):
            await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)

    assert (await _instance(db_session, first)).state == InstanceState.RUNNING.value
    assert first in await driver.conversations()
    assert await _active(db_session) == 1


async def test_a_sandbox_somebody_holds_is_not_given_up(db_session: AsyncSession, test_user: dict, driver, tmp_path):
    await _default_endpoint(db_session, test_user["id"])
    config = _config(tmp_path, max_live=1, max_per_user=1)

    async with httpx.AsyncClient(timeout=90) as client:
        first = await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)
        await _age(db_session, first, lease_seconds=120)
        with pytest.raises(SandboxLimitReachedError):
            await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)

    assert (await _instance(db_session, first)).state == InstanceState.RUNNING.value
    assert first in await driver.conversations()


async def test_a_full_host_gives_up_the_callers_own_sandbox_before_somebody_elses(
    db_session: AsyncSession, test_user: dict, test_user_2: dict, driver, tmp_path
):
    owner, other = test_user["id"], test_user_2["id"]
    await _default_endpoint(db_session, owner)
    await _default_endpoint(db_session, other)
    config = _config(tmp_path, max_live=2, max_per_user=1)

    async with httpx.AsyncClient(timeout=90) as client:
        mine = await create(db_session, owner, _request(), driver=driver, config=config, client=client)
        theirs = await create(db_session, other, _request(), driver=driver, config=config, client=client)
        await _age(db_session, mine)
        await _age(db_session, theirs)
        again = await create(db_session, other, _request(), driver=driver, config=config, client=client)

    assert (await _instance(db_session, theirs)).state == InstanceState.REMOVED.value
    assert (await _instance(db_session, mine)).state == InstanceState.RUNNING.value
    assert mine in await driver.conversations()
    assert again in await driver.conversations()


async def test_reopening_gives_up_an_idle_sandbox_instead_of_refusing(
    db_session: AsyncSession, test_user: dict, driver, tmp_path
):
    owner = test_user["id"]
    await _default_endpoint(db_session, owner)
    roomy = _config(tmp_path, max_live=2, max_per_user=2)

    async with httpx.AsyncClient(timeout=120) as client:
        reopened = await create(db_session, owner, _request(), driver=driver, config=roomy, client=client)
        idle = await create(db_session, owner, _request(), driver=driver, config=roomy, client=client)

        # The first conversation's container goes away as a reclaim would leave it, and its files remain.
        await driver.stop(reopened)
        await db_session.execute(
            update(SandboxInstance)
            .where(SandboxInstance.conversation_id == reopened)
            .values(state=InstanceState.REMOVED.value, removed_at=datetime.now(UTC))
        )
        await _age(db_session, idle)

        await ensure_runtime(
            db_session,
            reopened,
            owner,
            config=_config(tmp_path, max_live=1, max_per_user=1),
            driver=driver,
            client=client,
        )

    assert (await _instance(db_session, idle)).state == InstanceState.REMOVED.value
    assert idle not in await driver.conversations()
    assert (await _instance(db_session, reopened)).state == InstanceState.RUNNING.value
    assert reopened in await driver.conversations()
    assert await _active(db_session) == 1


@pytest.mark.parametrize("replacement", [False, True])
async def test_reclaim_revalidates_the_entire_route_before_retrying(
    db_session, test_db_engine, test_user, driver, tmp_path, monkeypatch, replacement
):
    owner = test_user["id"]
    old = await seed_selection(db_session, owner, MASTER, model=MODEL, key=PLACEHOLDER_KEY)
    old_id = old.provider.id
    config = _config(tmp_path, max_live=1, max_per_user=1)
    session = async_sessionmaker(test_db_engine, expire_on_commit=False)
    stop = driver.stop
    next_id = uuid4()
    async with httpx.AsyncClient(timeout=90) as client:
        first = await create(db_session, owner, _request(), driver=driver, config=config, client=client)
        await _age(db_session, first)

        async def stop_after_route_change(identifier):
            if identifier == first:
                async with session() as changed:
                    async with asyncio.timeout(15):
                        await lock(changed)
                        await changed.execute(update(ModelProvider).where(ModelProvider.id == old_id).values(revoked=True))
                        if replacement:
                            await changed.execute(delete(ExecutionPolicy).where(ExecutionPolicy.scope_key == scope_key(owner)))
                            await seed_selection(changed, owner, MASTER, model="replacement-model", key="replacement-test-key")
                        else:
                            await changed.commit()
            await stop(identifier)

        monkeypatch.setattr(driver, "stop", stop_after_route_change)
        request = ConversationCreate(conversation_id=next_id)
        if replacement:
            assert await create(db_session, owner, request, driver=driver, config=config, client=client) == str(next_id)
        else:
            with pytest.raises(NoModelCredentialError):
                await create(db_session, owner, request, driver=driver, config=config, client=client)
    assert set(await driver.conversations()) == ({str(next_id)} if replacement else set())
    row = await db_session.get(Conversation, str(next_id))
    if replacement:
        assert row is not None and row.model == "replacement-model"
        assert row.execution_snapshot["provider_id"] != old_id
    else:
        assert row is None


async def test_revocation_during_real_sandbox_boot_refuses_to_deliver_its_old_key(
    db_session, test_db_engine, test_user, driver, tmp_path, monkeypatch
):
    owner = test_user["id"]
    old = await seed_selection(db_session, owner, MASTER, model=MODEL, key=PLACEHOLDER_KEY)
    old_id = old.provider.id
    real_launch = driver.launch
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)
    identifier = uuid4()

    async def launch_then_revoke(spec):
        started = await real_launch(spec)
        async with sessions() as revocation, asyncio.timeout(15):
            await lock(revocation)
            await revocation.execute(update(ModelProvider).where(ModelProvider.id == old_id).values(revoked=True))
            await revocation.commit()
        return started

    monkeypatch.setattr(driver, "launch", launch_then_revoke)
    async with httpx.AsyncClient(timeout=90) as client:
        with pytest.raises(NoModelCredentialError):
            await create(
                db_session,
                owner,
                ConversationCreate(conversation_id=identifier),
                driver=driver,
                config=_config(tmp_path),
                client=client,
            )
    assert await driver.conversations() == []
    assert (await _instance(db_session, str(identifier))).state == InstanceState.FAILED.value
    assert await _active(db_session) == 0


async def test_automation_has_a_separate_capacity_ceiling_and_never_stops_an_interactive_sandbox(
    db_session, test_user, driver, tmp_path
):
    owner = test_user["id"]
    await _default_endpoint(db_session, owner)
    config = _config(tmp_path, max_live=4, max_per_user=4)
    async with httpx.AsyncClient(timeout=90) as client:

        async def start(*, scheduled=False, tags=None):
            return await create(
                db_session,
                owner,
                ConversationCreate(tags=tags or {}),
                driver=driver,
                config=config,
                client=client,
                scheduled=scheduled,
            )

        interactive = await start(tags={"automationid": "100"})
        another = await start()
        one = await start(scheduled=True)
        two = await start(scheduled=True)
        with pytest.raises(SandboxLimitReachedError):
            await start(scheduled=True)
        assert set(await driver.conversations()) == {interactive, another, one, two}
        # With only the automation budget full there is still no eviction.
        await driver.stop(another)
        await db_session.execute(
            update(SandboxInstance).where(SandboxInstance.conversation_id == another).values(state="removed")
        )
        await db_session.commit()
        with pytest.raises(SandboxLimitReachedError):
            await start(scheduled=True)
        assert set(await driver.conversations()) == {interactive, one, two}
    assert await db_session.scalar(select(SandboxEvent).where(SandboxEvent.kind == "reclaimed_quota")) is None
