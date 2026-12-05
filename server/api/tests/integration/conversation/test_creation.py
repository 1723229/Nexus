"""Starting a conversation end to end: a real Postgres, a real container, a real engine.

A placeholder key is enough, since the engine only stores it at create time; no model is called.
"""

import os
from uuid import uuid4

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.config.settings import settings
from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.conversation.creation import Provisioning, create
from src.modules.conversation.exceptions import (
    NoModelCredentialError,
    SandboxLimitReachedError,
    SandboxStartFailedError,
)
from src.modules.conversation.launch import session_dirs
from src.modules.conversation.models import Conversation
from src.modules.conversation.schemas import ConversationCreate
from src.modules.gateway.keys import session_key
from src.modules.model.models import ModelEndpoint
from src.modules.model.sealing import seal
from src.modules.sandbox.models import InstanceState, SandboxInstance

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
MASTER = "creation-test-master-key-of-at-least-32-bytes"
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
    return ConversationCreate(tags={"acpserver": "claude-code"})


async def _default_endpoint(db: AsyncSession, user: int) -> None:
    db.add(
        ModelEndpoint(
            agent_kind="claude-code",
            name="placeholder",
            base_url="http://127.0.0.1:9",
            api_key_ciphertext=seal(MASTER, PLACEHOLDER_KEY),
            created_by=user,
            default_model=MODEL,
            is_default=True,
        )
    )
    await db.commit()


async def _count(db: AsyncSession, model) -> int:
    return int((await db.execute(select(func.count()).select_from(model))).scalar_one())


async def test_a_started_conversation_is_running_and_its_engine_knows_it(
    db_session: AsyncSession, test_user: dict, driver, daemon, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "SANDBOX_HOST_MAX_CPU_MILLICORES", 900)
    monkeypatch.setattr(settings, "SANDBOX_HOST_MAX_MEMORY_MIB", 1000)
    await _default_endpoint(db_session, test_user["id"])

    async with httpx.AsyncClient(timeout=30) as client:
        conversation_id = await create(
            db_session, test_user["id"], _request(), driver=driver, config=_config(tmp_path), client=client
        )

        instance = (
            await db_session.execute(select(SandboxInstance).where(SandboxInstance.conversation_id == conversation_id))
        ).scalar_one()
        row = await db_session.get(Conversation, conversation_id, populate_existing=True)
        assert instance.state == InstanceState.RUNNING.value
        assert instance.endpoint and instance.container_id and instance.started_at
        host = daemon.api.inspect_container(instance.container_id)["HostConfig"]
        assert (host["NanoCpus"], host["Memory"]) == (900_000_000, 1000 * 1024 * 1024)
        assert row is not None and row.model == MODEL and not row.is_deleted
        assert session_dirs(str(tmp_path), conversation_id).workspace.is_dir()

        known = await client.get(
            f"{instance.endpoint}/api/conversations/{conversation_id}",
            headers={"x-session-api-key": session_key(MASTER, conversation_id, 0)},
        )
        wrong_generation = await client.get(
            f"{instance.endpoint}/api/conversations/{conversation_id}",
            headers={"x-session-api-key": session_key(MASTER, conversation_id, 1)},
        )

    assert known.status_code == 200, known.text[:300]
    assert wrong_generation.status_code in {401, 403}
    assert PLACEHOLDER_KEY not in known.text


async def test_a_caller_with_no_credentials_gets_nothing_written_and_no_container(
    db_session: AsyncSession, test_user: dict, driver, tmp_path
):
    async with httpx.AsyncClient(timeout=30) as client:
        with pytest.raises(NoModelCredentialError):
            await create(db_session, test_user["id"], _request(), driver=driver, config=_config(tmp_path), client=client)

    assert await _count(db_session, Conversation) == 0
    assert await _count(db_session, SandboxInstance) == 0


async def test_a_missing_image_leaves_nothing_counting_against_the_limits(
    db_session: AsyncSession, test_user: dict, driver, tmp_path
):
    await _default_endpoint(db_session, test_user["id"])
    config = _config(tmp_path, image="nexus-sandbox-missing:none", max_live=1, max_per_user=1)

    async with httpx.AsyncClient(timeout=30) as client:
        with pytest.raises(SandboxStartFailedError):
            await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)

        failed = (await db_session.execute(select(SandboxInstance))).scalar_one()
        hidden = (await db_session.execute(select(Conversation))).scalar_one()
        assert failed.state == InstanceState.FAILED.value
        assert hidden.is_deleted

        with pytest.raises(SandboxStartFailedError):
            await create(db_session, test_user["id"], _request(), driver=driver, config=config, client=client)


async def test_the_limit_is_checked_before_any_container_is_started(
    db_session: AsyncSession, test_user: dict, driver, tmp_path
):
    await _default_endpoint(db_session, test_user["id"])

    async with httpx.AsyncClient(timeout=30) as client:
        with pytest.raises(SandboxLimitReachedError):
            await create(
                db_session, test_user["id"], _request(), driver=driver, config=_config(tmp_path, max_per_user=0), client=client
            )

    assert await _count(db_session, Conversation) == 0
    assert not list(tmp_path.glob("sessions/*"))
