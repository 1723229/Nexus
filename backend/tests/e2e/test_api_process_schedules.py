"""Schedules through a real API process and a real taskiq worker, on the test-stack PostgreSQL and Redis.

The API runs with RUN_EXECUTION_MODE=taskiq beside a ``taskiq worker``.  The agent is the scripted minimal_acp.py.  The
poll is sent to the worker the way the taskiq scheduler sends it (a message for the ``schedules.poll`` task); only the
clock is not waited for, because the job is created in the past.
"""

import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, update

from src.modules.conversation.models import ConversationMessage
from src.modules.schedule.models import ScheduleJob
from tests.e2e.test_api_process_endings import _in_db, _login
from tests.e2e.test_api_process_taskiq import worker_api  # noqa: F401 - the fixture: an API and a worker
from tests.e2e.test_api_process_turn import BACKEND, WAIT, _environment

POLL = """
import asyncio
from src.infrastructure.taskiq.worker import default_broker
from src.modules.schedule.tasks import poll_schedules

async def main():
    await default_broker.startup()
    await poll_schedules.kiq()
    await default_broker.shutdown()

asyncio.run(main())
"""


_PREPARED: dict[tuple[str, str], tuple[str, str]] = {}


def _prepared(base, headers, name: str) -> tuple[str, str]:
    """The agent and the project a schedule named ``name`` uses; made once, so a repeated request finds them."""
    key = (base, name)
    if key not in _PREPARED:
        agent = httpx.post(
            base + "/api/agents/", json={"name": name, "provider": "dsh", "config": {}}, headers=headers, timeout=30
        )
        assert agent.status_code in (200, 201), agent.text
        project = httpx.post(base + "/api/projects", json={"name": "p-" + name}, headers=headers, timeout=30)
        assert project.status_code == 201, project.text
        _PREPARED[key] = (agent.json()["id"], project.json()["id"])
    return _PREPARED[key]


def _create(base, headers, name: str, **fields):
    agent_id, project_id = _prepared(base, headers, name)
    body = {
        "chatProjectId": project_id,
        "name": name,
        "prompt": "chunks sched|uled",
        "agent_id": agent_id,
        "cadence": {"frequency": "cron", "expression": "* * * * *"},
        "timezone": "UTC",
        "target": "new",
        "enabled": True,
        "clientRequestId": "req-" + name,
    } | fields
    return httpx.post(base + "/api/schedules", json=body, headers=headers, timeout=30)


def _listed(base, headers, schedule_id: str) -> dict:
    schedules = httpx.get(base + "/api/schedules", headers=headers, timeout=30).json()["schedules"]
    return next(item for item in schedules if item["id"] == schedule_id)


def _wait_for(base, headers, schedule_id: str, predicate, timeout: float = WAIT) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        shown = _listed(base, headers, schedule_id)
        if predicate(shown):
            return shown
        assert time.monotonic() < deadline, f"The schedule never reached the state asked for: {shown}"
        time.sleep(0.5)


def _replies(base, headers, conversation_id: str) -> list[str]:
    messages = httpx.get(f"{base}/api/conversations/{conversation_id}/messages", headers=headers, timeout=30).json()
    return [message["content"] for message in messages if message["role"] == "assistant"]


def test_a_schedule_is_made_edited_and_run_by_hand(worker_api, tmp_path):  # noqa: F811
    base, _ = worker_api
    headers = _login(base)

    made = _create(base, headers, "by-hand")
    assert made.status_code == 201, made.text
    schedule = made.json()
    assert schedule["cadence"] == {"frequency": "cron", "expression": "* * * * *"}
    assert (schedule["runCount"], schedule["failureCount"], schedule["inFlight"]) == (0, 0, [])
    assert schedule["configRevision"] == 0 and "lastRun" not in schedule

    again = _create(base, headers, "by-hand")  # the same request, sent again
    assert again.json()["id"] == schedule["id"]

    run = httpx.post(f"{base}/api/schedules/{schedule['id']}/run", json={}, headers=headers, timeout=60)
    assert run.status_code == 201, run.text
    assert run.json()["status"] == "started" and run.json()["scheduleId"] == schedule["id"]
    conversation_id = run.json()["conversationId"]

    shown = _wait_for(base, headers, schedule["id"], lambda item: item.get("lastRun", {}).get("status") == "success")
    assert (shown["runCount"], shown["failureCount"], shown["inFlight"]) == (1, 0, [])
    assert shown["lastRun"]["conversationId"] == conversation_id
    assert _replies(base, headers, conversation_id) == ["scheduled"]

    renamed = httpx.patch(
        f"{base}/api/schedules/{schedule['id']}",
        json={"name": "renamed", "expectedConfigRevision": 0},
        headers=headers,
        timeout=30,
    )
    assert renamed.status_code == 200 and renamed.json()["configRevision"] == 1
    stale = httpx.patch(
        f"{base}/api/schedules/{schedule['id']}",
        json={"name": "from an old copy", "expectedConfigRevision": 0},
        headers=headers,
        timeout=30,
    )
    assert stale.status_code == 409
    assert _listed(base, headers, schedule["id"])["name"] == "renamed"

    deleted = httpx.delete(f"{base}/api/schedules/{schedule['id']}", headers=headers, timeout=30)
    assert deleted.status_code == 200 and deleted.json() == {"id": schedule["id"]}
    assert httpx.get(f"{base}/api/schedules/{schedule['id']}", headers=headers, timeout=30).status_code == 404


def test_a_schedule_that_cannot_fire_or_fires_too_often_is_refused(worker_api):  # noqa: F811
    base, _ = worker_api
    headers = _login(base)

    never = _create(base, headers, "never", cadence={"frequency": "cron", "expression": "0 0 31 2 *"})
    often = _create(base, headers, "often", cadence={"frequency": "cron", "expression": "*/30 * * * * *"})
    no_key = _create(base, headers, "no-key", clientRequestId="")
    limits = httpx.get(base + "/api/schedules", headers=headers, timeout=30).json()["limits"]

    assert (never.status_code, often.status_code, no_key.status_code) == (422, 422, 422)
    assert limits == {"maxPerUser": 100, "minIntervalMinutes": 1, "requireProject": True}


def test_the_poll_the_scheduler_sends_makes_a_due_schedule_run_in_the_worker(worker_api):  # noqa: F811
    base, _ = worker_api
    headers = _login(base)
    made = _create(base, headers, "polled")
    assert made.status_code == 201, made.text
    schedule_id = made.json()["id"]

    async def backdate(factory):
        async with factory() as db:
            await db.execute(
                update(ScheduleJob)
                .where(ScheduleJob.id == int(schedule_id))
                .values(created_at=datetime.now(UTC) - timedelta(minutes=10))
            )
            await db.commit()

    _in_db(backdate)
    sent = subprocess.run(
        [sys.executable, "-c", POLL],
        cwd=BACKEND,
        env=_environment(BACKEND / ".data" / "unused"),
        capture_output=True,
        text=True,
    )
    assert sent.returncode == 0, sent.stderr[-2000:]

    shown = _wait_for(base, headers, schedule_id, lambda item: item.get("lastRun", {}).get("status") == "success")
    assert (shown["runCount"], shown["failureCount"]) == (1, 0)

    async def what_was_said(factory):
        async with factory() as db:
            return list(
                await db.scalars(
                    select(ConversationMessage.content).where(
                        ConversationMessage.conversation_id == int(shown["lastRun"]["conversationId"]),
                        ConversationMessage.role == "user",
                    )
                )
            )

    assert _in_db(what_was_said) == ["chunks sched|uled"]
