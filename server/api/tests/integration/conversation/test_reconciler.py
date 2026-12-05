"""The reconciler compares a real Postgres with a real Docker daemon and corrects whichever has drifted."""

import os
import uuid
from datetime import UTC, datetime, timedelta

import docker
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.conversation.models import Conversation
from src.modules.conversation.reconciler import reconcile
from src.modules.conversation.reservation import reserve
from src.modules.conversation.schemas import ConversationCreate
from src.modules.sandbox.launch import LaunchSpec
from src.modules.sandbox.models import InstanceState, SandboxInstance

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")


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
    """A deployment name of its own, so a pass never sees the containers of any other test."""
    name = f"reconcile-{uuid.uuid4().hex[:8]}"

    yield name

    for container in daemon.containers.list(all=True, filters={"label": f"nexus.deployment={name}"}):
        try:
            container.remove(force=True)
        except NotFound:
            pass


@pytest.fixture
def driver(daemon: docker.DockerClient, deployment: str) -> DockerSandboxDriver:
    return DockerSandboxDriver(deployment=deployment, client=daemon)


def _request() -> ConversationCreate:
    return ConversationCreate(tags={"acpserver": "claude-code"})


async def _reserved(db: AsyncSession, user: int, *, state: str, status: str = "idle") -> str:
    """A conversation with one instance in ``state``, no container yet."""
    identifier = await reserve(db, user, _request(), max_live=50, max_per_user=50)
    await db.execute(update(SandboxInstance).where(SandboxInstance.conversation_id == identifier).values(state=state))
    await db.execute(update(Conversation).where(Conversation.id == identifier).values(execution_status=status))
    await db.commit()

    return identifier


async def _start_container(driver: DockerSandboxDriver, identifier: str) -> None:
    await driver.launch(LaunchSpec(conversation_id=identifier, image=IMAGE, labels={"nexus.test": "reconciler"}))


async def _instance(db: AsyncSession, identifier: str) -> SandboxInstance:
    found = await db.execute(
        select(SandboxInstance).where(SandboxInstance.conversation_id == identifier).execution_options(populate_existing=True)
    )

    return found.scalar_one()


async def _status(db: AsyncSession, identifier: str) -> str:
    found = await db.execute(
        select(Conversation.execution_status).where(Conversation.id == identifier).execution_options(populate_existing=True)
    )

    return str(found.scalar_one())


def _exists(daemon: docker.DockerClient, driver: DockerSandboxDriver, identifier: str) -> bool:
    try:
        daemon.containers.get(driver.container_name(identifier))
    except NotFound:
        return False

    return True


async def test_a_running_instance_whose_container_is_gone_is_removed_and_its_conversation_goes_idle(
    db_session: AsyncSession, test_user: dict, driver: DockerSandboxDriver
):
    identifier = await _reserved(db_session, test_user["id"], state=InstanceState.RUNNING.value, status="running")

    report = await reconcile(db_session, driver=driver)

    assert report is not None
    assert report.vanished == [identifier]
    instance = await _instance(db_session, identifier)
    assert instance.state == InstanceState.REMOVED.value
    assert instance.removed_at is not None
    assert instance.key_generation == 1
    assert await _status(db_session, identifier) == "idle"


@pytest.mark.parametrize("status", ["finished", "error", "paused"])
async def test_a_conversation_that_was_not_running_keeps_its_status_when_its_container_is_gone(
    db_session: AsyncSession, test_user: dict, driver: DockerSandboxDriver, status: str
):
    identifier = await _reserved(db_session, test_user["id"], state=InstanceState.RUNNING.value, status=status)

    await reconcile(db_session, driver=driver)

    assert (await _instance(db_session, identifier)).state == InstanceState.REMOVED.value
    assert await _status(db_session, identifier) == status


async def test_a_stopping_instance_whose_container_is_gone_is_removed_without_moving_its_key(
    db_session: AsyncSession, test_user: dict, driver: DockerSandboxDriver
):
    identifier = await _reserved(db_session, test_user["id"], state=InstanceState.STOPPING.value)

    report = await reconcile(db_session, driver=driver)

    assert report is not None
    assert report.vanished == [identifier]
    instance = await _instance(db_session, identifier)
    assert instance.state == InstanceState.REMOVED.value
    assert instance.key_generation == 0


async def test_a_stopping_instance_whose_container_is_still_there_is_stopped_again(
    db_session: AsyncSession, test_user: dict, daemon: docker.DockerClient, driver: DockerSandboxDriver
):
    identifier = await _reserved(db_session, test_user["id"], state=InstanceState.STOPPING.value)
    await _start_container(driver, identifier)
    assert _exists(daemon, driver, identifier)

    report = await reconcile(db_session, driver=driver)

    assert report is not None
    assert report.retried == [identifier]
    assert not _exists(daemon, driver, identifier)
    assert (await _instance(db_session, identifier)).state == InstanceState.REMOVED.value


async def test_a_container_the_database_does_not_know_is_stopped(
    db_session: AsyncSession, daemon: docker.DockerClient, driver: DockerSandboxDriver
):
    orphan = str(uuid.uuid4())
    await _start_container(driver, orphan)
    assert _exists(daemon, driver, orphan)

    report = await reconcile(db_session, driver=driver)

    assert report is not None
    assert report.orphans == [orphan]
    assert not _exists(daemon, driver, orphan)


@pytest.mark.parametrize("state", [InstanceState.CREATING.value, InstanceState.RUNNING.value])
async def test_a_container_with_a_live_instance_is_left_alone(
    db_session: AsyncSession, test_user: dict, daemon: docker.DockerClient, driver: DockerSandboxDriver, state: str
):
    identifier = await _reserved(db_session, test_user["id"], state=state, status="running")
    await _start_container(driver, identifier)

    report = await reconcile(db_session, driver=driver)

    assert report is not None
    assert (report.vanished, report.retried, report.orphans, report.failed) == ([], [], [], [])
    assert _exists(daemon, driver, identifier)
    assert (await _instance(db_session, identifier)).state == state
    assert await _status(db_session, identifier) == "running"


async def test_a_container_of_another_deployment_is_not_touched(
    db_session: AsyncSession, daemon: docker.DockerClient, driver: DockerSandboxDriver
):
    other = DockerSandboxDriver(deployment=f"reconcile-other-{uuid.uuid4().hex[:8]}", client=daemon)
    foreign = str(uuid.uuid4())
    await _start_container(other, foreign)
    try:
        report = await reconcile(db_session, driver=driver)

        assert report is not None
        assert report.orphans == []
        assert _exists(daemon, other, foreign)
    finally:
        await other.stop(foreign)


async def test_a_second_pass_finds_nothing_more_to_do(db_session: AsyncSession, test_user: dict, driver: DockerSandboxDriver):
    await _reserved(db_session, test_user["id"], state=InstanceState.RUNNING.value, status="running")
    await reconcile(db_session, driver=driver)

    again = await reconcile(db_session, driver=driver)

    assert again is not None
    assert (again.vanished, again.retried, again.orphans, again.failed) == ([], [], [], [])


async def test_a_crashed_first_start_releases_quota_but_a_live_start_is_left_alone(
    db_session, test_db_engine, test_user, daemon, driver
):
    cid = await _reserved(db_session, test_user["id"], state="creating")
    await db_session.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == cid)
        .values(created_at=datetime.now(UTC) - timedelta(hours=1))
    )
    await db_session.commit()
    await _start_container(driver, cid)
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)
    async with sessions() as launcher:
        await launcher.scalar(select(Conversation).where(Conversation.id == cid).with_for_update())
        await launcher.scalar(select(SandboxInstance).where(SandboxInstance.conversation_id == cid).with_for_update())
        await reconcile(db_session, driver=driver)
        assert (await _instance(db_session, cid)).state == "creating"

    await reconcile(db_session, driver=driver)
    assert (await _instance(db_session, cid)).state == "stopping"
    assert await db_session.scalar(select(Conversation.is_deleted).where(Conversation.id == cid))
    await reconcile(db_session, driver=driver)
    assert (await _instance(db_session, cid)).state == "removed"
    assert not _exists(daemon, driver, cid)
