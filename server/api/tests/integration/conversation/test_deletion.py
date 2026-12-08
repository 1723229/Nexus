"""Deleting a conversation, decided on a real Postgres and, once, a real container."""

import os
import uuid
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
from src.modules.conversation.deletion import remove
from src.modules.conversation.exceptions import ConversationNotFoundError
from src.modules.conversation.launch import session_dirs
from src.modules.conversation.models import Conversation
from src.modules.conversation.reservation import reserve
from src.modules.conversation.schemas import ConversationCreate
from src.modules.conversation.service import ConversationService
from src.modules.model.routing import choose
from src.modules.sandbox.models import InstanceState, SandboxInstance
from tests.model_routing import seed_selection, selection_identity

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
MASTER = "deletion-test-master-key-of-at-least-32-bytes"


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
    return ConversationCreate()


async def _running(db: AsyncSession, user: int) -> str:
    """A conversation whose instance is running at an address nothing listens on, so no container is involved."""
    selection = await seed_selection(db, user, MASTER)
    reservation = await reserve(db, user, _request(), max_live=50, max_per_user=50, identity=selection_identity(selection))
    assert reservation.conversation_id is not None
    identifier = reservation.conversation_id
    await db.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == identifier)
        .values(state=InstanceState.RUNNING.value, endpoint="http://127.0.0.1:9")
    )
    await db.commit()

    return identifier


async def _instance(db: AsyncSession, identifier: str) -> SandboxInstance:
    found = await db.execute(
        select(SandboxInstance).where(SandboxInstance.conversation_id == identifier).execution_options(populate_existing=True)
    )

    return found.scalar_one()


async def test_the_creator_deletes_and_nothing_is_left_counting(db_session: AsyncSession, test_user: dict, driver):
    identifier = await _running(db_session, test_user["id"])

    await remove(db_session, identifier, test_user["id"], driver=driver)

    row = await db_session.get(Conversation, identifier, populate_existing=True)
    instance = await _instance(db_session, identifier)
    assert row is not None and row.is_deleted and row.deleted_at is not None
    assert instance.state == InstanceState.REMOVED.value
    assert instance.removed_at is not None
    assert instance.key_generation == 1
    assert (await ConversationService().list_page(test_user["id"], db_session)).items == []
    selected = await choose(db_session, test_user["id"])
    assert selected is not None
    reservation = await reserve(
        db_session, test_user["id"], _request(), max_live=1, max_per_user=1, identity=selection_identity(selected)
    )
    assert reservation.conversation_id is not None
    assert reservation.conversation_id != identifier


async def test_somebody_who_cannot_see_the_conversation_is_told_it_does_not_exist_and_nothing_changes(
    db_session: AsyncSession, test_user: dict, driver
):
    identifier = await _running(db_session, test_user["id"])

    with pytest.raises(ConversationNotFoundError):
        await remove(db_session, identifier, 2_000_000_000, driver=driver)

    row = await db_session.get(Conversation, identifier, populate_existing=True)
    instance = await _instance(db_session, identifier)
    assert row is not None and not row.is_deleted
    assert (instance.state, instance.key_generation) == (InstanceState.RUNNING.value, 0)


async def test_an_id_that_was_never_used_is_not_found(db_session: AsyncSession, test_user: dict, driver):
    with pytest.raises(ConversationNotFoundError):
        await remove(db_session, str(uuid.uuid4()), test_user["id"], driver=driver)


async def test_deleting_twice_answers_not_found_the_second_time(db_session: AsyncSession, test_user: dict, driver):
    identifier = await _running(db_session, test_user["id"])
    await remove(db_session, identifier, test_user["id"], driver=driver)

    with pytest.raises(ConversationNotFoundError):
        await remove(db_session, identifier, test_user["id"], driver=driver)


async def test_deleting_stops_the_real_container_and_keeps_the_directories(
    db_session: AsyncSession, test_user: dict, daemon: docker.DockerClient, driver, tmp_path
):
    await seed_selection(db_session, test_user["id"], MASTER)
    config = Provisioning(image=IMAGE, data_dir=str(tmp_path), master_key=MASTER, max_live=50, max_per_user=50)
    async with httpx.AsyncClient(timeout=30) as client:
        identifier = await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)
    assert daemon.containers.get(driver.container_name(identifier)).status == "running"

    await remove(db_session, identifier, test_user["id"], driver=driver)

    with pytest.raises(NotFound):
        daemon.containers.get(driver.container_name(identifier))
    assert (await _instance(db_session, identifier)).state == InstanceState.REMOVED.value
    assert session_dirs(str(tmp_path), identifier).workspace.is_dir()
