import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.conversation import status_sync
from src.modules.conversation.models import Conversation
from src.modules.sandbox.models import SandboxInstance


@pytest.mark.asyncio
async def test_sync_visits_later_pages_and_keeps_a_concurrent_rename(db_session, test_db_engine, test_user, monkeypatch):
    monkeypatch.setattr(status_sync, "BATCH", 2)
    ids = [f"status-{i}" for i in range(5)]
    db_session.add_all(Conversation(id=cid, owner_id=test_user["id"]) for cid in ids)
    await db_session.flush()
    db_session.add_all(SandboxInstance(conversation_id=cid, state="running", endpoint="http://engine") for cid in ids)
    await db_session.commit()
    calls = []

    async def engine(request):
        cid = request.url.path.rsplit("/", 1)[-1]
        calls.append(cid)
        if cid == ids[0]:
            async with AsyncSession(test_db_engine) as writer:
                await writer.execute(update(Conversation).where(Conversation.id == cid).values(title="My title"))
                await writer.commit()
        return httpx.Response(200, json={"execution_status": "finished", "title": "Engine title"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as client:
        result = await status_sync.sync_status(db_session, client=client, master_key="qa-secret")
    assert result.looked_at == len(ids)
    assert calls == ids
    rows = (await db_session.execute(select(Conversation.title, Conversation.execution_status).order_by(Conversation.id))).all()
    assert rows == [("My title", "finished")] + [("Engine title", "finished")] * 4


@pytest.mark.asyncio
async def test_response_from_retired_engine_cannot_update_replacement(db_session, test_db_engine, test_user):
    cid = "replaced-before-response"
    db_session.add(Conversation(id=cid, owner_id=test_user["id"]))
    await db_session.flush()
    db_session.add(SandboxInstance(conversation_id=cid, state="running", endpoint="http://old"))
    await db_session.commit()

    async def replace(_request):
        async with AsyncSession(test_db_engine) as worker:
            await worker.execute(update(SandboxInstance).where(SandboxInstance.conversation_id == cid).values(state="removed"))
            worker.add(SandboxInstance(conversation_id=cid, state="running", endpoint="http://new", key_generation=1))
            await worker.commit()
        return httpx.Response(200, json={"execution_status": "running", "title": "Stale"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(replace)) as client:
        result = await status_sync.sync_status(db_session, client=client, master_key="qa-secret")
    assert result.changed == 0
    conversation = await db_session.get(Conversation, cid)
    assert conversation.title is None and conversation.execution_status == "idle"
    replacement = await db_session.scalar(select(SandboxInstance).where(SandboxInstance.key_generation == 1))
    assert replacement.last_active_at is None


def test_public_usage_retains_totals_without_executor_fields():
    metrics = {
        "model_name": "internal-engine",
        "accumulated_cost": 1.5,
        "accumulated_token_usage": {"model": "internal-engine", "prompt_tokens": 8, "response_id": "private"},
    }
    for info in ({"metrics": metrics}, {"stats": {"usage_to_metrics": {"internal-engine": metrics}}}):
        public = status_sync.kept_metrics(info)
        assert public["accumulated_cost"] == 1.5
        assert public["accumulated_token_usage"]["prompt_tokens"] == 8
        assert "internal-engine" not in str(public) and "response_id" not in str(public)
