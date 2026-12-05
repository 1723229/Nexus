"""The same private scheduled tasks reached through the MCP transport and the web service."""

from uuid import uuid4

import httpx2
from fastapi import FastAPI
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.infrastructure.config.settings import settings
from src.modules.conversation.models import Conversation
from src.modules.schedule import agent_tools
from src.modules.schedule.routes import router
from src.modules.schedule.schemas import ScheduleCreate
from src.modules.schedule.service import ScheduleService


async def test_private_tools_use_the_owner_and_recheck_access_on_every_call(
    monkeypatch, db_session, test_db_engine, test_user, test_user_2
):
    base = "http://api.test"
    monkeypatch.setattr(settings, "SANDBOX_PLATFORM_API_URL", base)
    monkeypatch.setattr(agent_tools, "local_session", async_sessionmaker(test_db_engine, expire_on_commit=False))
    cid = str(uuid4())
    owner, other = test_user["id"], test_user_2["id"]
    conversation = Conversation(id=cid, owner_id=owner, injected={"schedule_tools": True})
    db_session.add(conversation)
    await db_session.commit()
    schedules = ScheduleService()
    task = ScheduleCreate(name="Annual review", cron="0 9 1 7 *", prompt="Review the schedule")
    foreign = await schedules.create(task.model_copy(update={"name": "Another account"}), other, db_session)

    app = FastAPI()
    app.include_router(router)
    config = agent_tools.connection(base, settings.SECRET_KEY, cid)
    async with app.router.lifespan_context(app), httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as client:
        assert (await client.post(config["url"])).status_code == 401
        client.headers.update(config["headers"])
        async with streamable_http_client(config["url"], http_client=client) as streams, ClientSession(*streams[:2]) as session:
            await session.initialize()
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert names == {
                "list_schedules",
                "create_schedule",
                "update_schedule",
                "delete_schedule",
                "run_schedule",
                "schedule_history",
            }
            answer = await session.call_tool("create_schedule", {"task": task.model_dump()})
            assert not answer.is_error
            [created] = await schedules.list_mine(owner, db_session)
            assert created.name == task.name
            assert (await session.call_tool("create_schedule", {"task": task.model_dump()})).is_error
            result = await session.call_tool("list_schedules")
            assert not result.is_error and foreign.name not in str(result.content)
            assert (await session.call_tool("update_schedule", {"job_id": foreign.id, "changes": {"enabled": False}})).is_error
            assert (await schedules.get(foreign.id, other, db_session)).enabled
            assert not (
                await session.call_tool("update_schedule", {"job_id": created.id, "changes": {"enabled": False}})
            ).is_error
            assert not (await schedules.get(created.id, owner, db_session)).enabled
            conversation.injected = {"schedule_tools": False}
            await db_session.commit()
            assert (await session.call_tool("list_schedules")).is_error
