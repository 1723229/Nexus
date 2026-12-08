"""Lifecycle races use independent PostgreSQL transactions and a controlled Docker response."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.modules.conversation.creation import Provisioning
from src.modules.conversation.exceptions import SandboxDataMissingError, SandboxStartFailedError
from src.modules.conversation.launch import prepare, session_dirs
from src.modules.conversation.lifecycle import finish_stop
from src.modules.conversation.models import Conversation
from src.modules.conversation.reconciler import reconcile
from src.modules.conversation.recovery import ensure_runtime
from src.modules.conversation.reservation import reserve
from src.modules.conversation.schemas import ConversationCreate
from src.modules.sandbox.driver import SandboxDriver
from src.modules.sandbox.launch import RunningSandbox
from src.modules.sandbox.models import InstanceState, SandboxInstance
from tests.model_routing import seed_selection, selection_identity

pytestmark = pytest.mark.asyncio


async def _reclaimed(db, owner, tmp_path):
    selection = await seed_selection(db, owner, "test-master")
    reservation = await reserve(
        db, owner, ConversationCreate(), max_live=1, max_per_user=1, identity=selection_identity(selection)
    )
    assert reservation.conversation_id is not None
    cid = reservation.conversation_id
    await db.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == cid)
        .values(state=InstanceState.REMOVED.value, key_generation=3, lease_generation=8, image_digest="original-image")
    )
    await db.commit()
    config = Provisioning("different-default", str(tmp_path), "test-master", 1, 1)
    dirs = session_dirs(config.data_dir, cid)
    prepare(dirs)
    (dirs.conversations / UUID(cid).hex).mkdir()
    return cid, config


async def test_concurrent_open_uses_one_reserved_slot_and_never_runs_agent(db_session, test_db_engine, test_user, tmp_path):
    owner = test_user["id"]
    cid, config = await _reclaimed(db_session, owner, tmp_path)
    driver = AsyncMock(spec=SandboxDriver)
    driver.launch.return_value = RunningSandbox("new", "http://engine", "original-image")
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)
    requests = []
    lease_busy = True

    def read_only(request):
        nonlocal lease_busy
        requests.append((request.method, request.url.path))
        if request.url.path.endswith("/events/count"):
            if lease_busy:
                lease_busy = False
                return httpx.Response(404)
            return httpx.Response(200, json=0)
        return httpx.Response(200, json={"id": cid, "execution_status": "paused"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(read_only)) as client:

        async def open_tab():
            async with sessions() as db:
                await ensure_runtime(db, cid, owner, config=config, driver=driver, client=client)

        await asyncio.gather(open_tab(), open_tab())

    driver.launch.assert_awaited_once()
    assert driver.launch.await_args.args[0].image == "original-image"
    assert set(requests) == {
        ("GET", "/alive"),
        ("GET", f"/api/conversations/{cid}"),
        ("GET", f"/api/conversations/{cid}/events/count"),
    }
    running = (await db_session.scalars(select(SandboxInstance).where(SandboxInstance.state == "running"))).one()
    assert running.key_generation > 3 and running.lease_generation > 8
    assert not await finish_stop(db_session, cid, 3, driver)
    driver.stop.assert_not_awaited()


async def test_failed_restore_preserves_conversation_and_retry_uses_new_key(db_session, test_user, tmp_path):
    owner = test_user["id"]
    cid, config = await _reclaimed(db_session, owner, tmp_path)
    driver = AsyncMock(spec=SandboxDriver)
    directory = session_dirs(config.data_dir, cid).conversations / UUID(cid).hex
    directory.rmdir()
    driver.launch.return_value = RunningSandbox("new", "http://engine", "original-image")
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=0))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(SandboxDataMissingError):
            await ensure_runtime(db_session, cid, owner, config=config, driver=driver, client=client)
        driver.launch.assert_not_awaited()
        assert not (await db_session.get(Conversation, cid)).is_deleted
        directory.mkdir()
        await ensure_runtime(db_session, cid, owner, config=config, driver=driver, client=client)
    instances = list(await db_session.scalars(select(SandboxInstance).order_by(SandboxInstance.id)))
    assert [row.state for row in instances] == ["removed", "failed", "running"]
    assert [row.key_generation for row in instances] == [3, 4, 5]


async def test_engine_failure_does_not_replace_a_live_container(db_session, test_user, tmp_path):
    owner = test_user["id"]
    cid, config = await _reclaimed(db_session, owner, tmp_path)
    await db_session.execute(
        update(SandboxInstance).where(SandboxInstance.conversation_id == cid).values(state="running", endpoint="http://engine")
    )
    await db_session.commit()
    driver = AsyncMock(spec=SandboxDriver)
    driver.conversations.return_value = [cid]
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(503))) as client:
        with pytest.raises(SandboxStartFailedError):
            await ensure_runtime(db_session, cid, owner, config=config, driver=driver, client=client)
    driver.stop.assert_not_awaited()
    driver.launch.assert_not_awaited()


@pytest.mark.parametrize("failed_generation", [2, 3])
async def test_only_skip_the_dead_endpoint_probe_for_the_observed_generation(
    db_session, test_user, tmp_path, failed_generation
):
    owner = test_user["id"]
    cid, config = await _reclaimed(db_session, owner, tmp_path)
    await db_session.execute(
        update(SandboxInstance).where(SandboxInstance.conversation_id == cid).values(state="running", endpoint="http://old")
    )
    await db_session.commit()
    driver = AsyncMock(spec=SandboxDriver)
    driver.conversations.return_value = []
    driver.launch.return_value = RunningSandbox("new", "http://new", "original-image")
    hosts = []

    def probe(request):
        hosts.append(request.url.host)
        if request.url.host == "old":
            raise httpx.ConnectError("gone")
        return httpx.Response(200, json=0)

    async with httpx.AsyncClient(transport=httpx.MockTransport(probe)) as client:
        await ensure_runtime(
            db_session, cid, owner, config=config, driver=driver, client=client, disconnected_generation=failed_generation
        )
    assert ("old" in hosts) == (failed_generation != 3)
    assert "new" in hosts
    driver.launch.assert_awaited_once()


async def test_abandoned_restore_releases_quota_and_retains_data(db_session, test_user, tmp_path):
    cid, _ = await _reclaimed(db_session, test_user["id"], tmp_path)
    await db_session.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == cid)
        .values(state="creating", created_at=datetime.now(UTC) - timedelta(hours=1))
    )
    await db_session.commit()
    driver = AsyncMock(spec=SandboxDriver)
    driver.conversations.return_value = []
    await reconcile(db_session, driver=driver)
    await reconcile(db_session, driver=driver)
    assert await db_session.scalar(select(SandboxInstance.state)) == "removed"
    assert not (await db_session.get(Conversation, cid)).is_deleted
