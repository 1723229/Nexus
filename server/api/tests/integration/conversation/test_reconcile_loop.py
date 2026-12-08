"""The reconcile loop, run for real: a real Postgres, a real Docker daemon, and the clock.

The loop is what replaced a once-a-minute cron, so what matters is that it keeps correcting on its own
interval, survives a pass that fails, can run in several workers at once without doing the work twice,
and stops cleanly when the worker does.
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime

import docker
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.conversation.models import Conversation
from src.modules.conversation.schemas import ConversationCreate
from src.modules.conversation.tasks import reconcile_forever
from src.modules.sandbox.launch import LaunchSpec
from src.modules.sandbox.models import InstanceState, SandboxEvent, SandboxInstance
from tests.model_routing import reserve_test_conversation

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
INTERVAL = 0.2
PATIENCE = 30.0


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
async def deployment(daemon: docker.DockerClient):
    name = f"loop-{uuid.uuid4().hex[:8]}"

    yield name

    for container in daemon.containers.list(all=True, filters={"label": f"nexus.deployment={name}"}):
        try:
            container.remove(force=True)
        except NotFound:
            pass


@pytest.fixture
def driver(daemon: docker.DockerClient, deployment: str) -> DockerSandboxDriver:
    return DockerSandboxDriver(deployment=deployment, client=daemon)


@pytest.fixture
def sessions(test_db_engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(test_db_engine, expire_on_commit=False)


async def _running_without_a_container(db: AsyncSession, user: int) -> str:
    identifier = await reserve_test_conversation(db, user, ConversationCreate(tags={}), max_live=50, max_per_user=50)
    await db.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == identifier)
        .values(state=InstanceState.RUNNING.value, endpoint="http://127.0.0.1:9", started_at=datetime.now(UTC))
    )
    await db.execute(update(Conversation).where(Conversation.id == identifier).values(execution_status="running"))
    await db.commit()

    return identifier


async def _state(sessions: async_sessionmaker[AsyncSession], identifier: str) -> str:
    async with sessions() as db:
        return str(
            (await db.execute(select(SandboxInstance.state).where(SandboxInstance.conversation_id == identifier))).scalar_one()
        )


async def _eventually(check, *, patience: float = PATIENCE) -> None:
    deadline = asyncio.get_running_loop().time() + patience
    while not await check():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("the loop did not make the correction in time")
        await asyncio.sleep(0.05)


async def _stopped(loop: asyncio.Task) -> None:
    loop.cancel()
    with pytest.raises(asyncio.CancelledError):
        await loop


async def test_the_loop_corrects_a_vanished_container_on_its_own(db_session, test_user, driver, sessions):
    identifier = await _running_without_a_container(db_session, test_user["id"])
    loop = asyncio.create_task(reconcile_forever(driver, sessions, INTERVAL))

    async def removed() -> bool:
        return await _state(sessions, identifier) == InstanceState.REMOVED.value

    try:
        await _eventually(removed)
    finally:
        await _stopped(loop)

    row = await db_session.get(Conversation, identifier, populate_existing=True)
    assert row is not None and row.execution_status == "idle"


async def test_the_loop_keeps_correcting_things_that_drift_later(db_session, test_user, driver, sessions):
    loop = asyncio.create_task(reconcile_forever(driver, sessions, INTERVAL))
    try:
        for _ in range(3):
            identifier = await _running_without_a_container(db_session, test_user["id"])

            async def removed(identifier: str = identifier) -> bool:
                return await _state(sessions, identifier) == InstanceState.REMOVED.value

            await _eventually(removed)
    finally:
        await _stopped(loop)


async def test_the_loop_stops_an_orphan_container(driver, sessions):
    orphan = str(uuid.uuid4())
    await driver.launch(LaunchSpec(conversation_id=orphan, image=IMAGE, labels={"nexus.test": "loop"}))
    assert orphan in await driver.conversations()
    loop = asyncio.create_task(reconcile_forever(driver, sessions, INTERVAL))

    async def gone() -> bool:
        return orphan not in await driver.conversations()

    try:
        await _eventually(gone)
    finally:
        await _stopped(loop)


async def test_a_pass_that_fails_does_not_end_the_loop(db_session, test_user, driver, sessions, monkeypatch):
    failures = {"left": 3}
    real = driver.conversations

    async def flaky() -> list[str]:
        if failures["left"] > 0:
            failures["left"] -= 1
            raise RuntimeError("the daemon went away")
        present: list[str] = await real()
        return present

    monkeypatch.setattr(driver, "conversations", flaky)
    identifier = await _running_without_a_container(db_session, test_user["id"])
    loop = asyncio.create_task(reconcile_forever(driver, sessions, INTERVAL))

    async def removed() -> bool:
        return await _state(sessions, identifier) == InstanceState.REMOVED.value

    try:
        await _eventually(removed)
    finally:
        await _stopped(loop)

    assert failures["left"] == 0


async def test_several_loops_do_the_work_once(db_session, test_user, driver, sessions):
    identifiers = [await _running_without_a_container(db_session, test_user["id"]) for _ in range(5)]
    loops = [asyncio.create_task(reconcile_forever(driver, sessions, INTERVAL)) for _ in range(4)]

    async def all_removed() -> bool:
        return all([await _state(sessions, identifier) == InstanceState.REMOVED.value for identifier in identifiers])

    try:
        await _eventually(all_removed)
        await asyncio.sleep(INTERVAL * 5)
    finally:
        for loop in loops:
            await _stopped(loop)

    async with sessions() as db:
        rows = (await db.scalars(select(SandboxInstance))).all()
        events = (await db.scalars(select(SandboxEvent).where(SandboxEvent.kind == "reconcile_removed"))).all()
    assert sorted(row.conversation_id for row in rows) == sorted(identifiers)
    assert all(row.key_generation == 1 for row in rows)
    assert len(events) == len(rows)
    assert {(event.conversation_id, event.instance_id) for event in events} == {(row.conversation_id, row.id) for row in rows}


async def test_cancelling_the_loop_ends_it_promptly_even_between_passes(driver, sessions):
    loop = asyncio.create_task(reconcile_forever(driver, sessions, 60.0))
    await asyncio.sleep(0.3)

    started = asyncio.get_running_loop().time()
    await _stopped(loop)

    assert asyncio.get_running_loop().time() - started < 2.0
    assert loop.done()
