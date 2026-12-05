"""Scheduled tasks through the full route layer, on two real workers and a real login."""

import httpx
from sqlalchemy import func, select, update

from src.modules.schedule.models import ScheduleDisableEvent, ScheduleExecution, ScheduleJob
from src.modules.user.models import User

PATH = "/api/schedules"


def _job(**change: object) -> dict[str, object]:
    return {"name": "morning", "cron": "0 9 * * *", "timezone": "Asia/Shanghai", "prompt": "Summarize the news", **change}


async def _count(live, model) -> int:
    async with live.sessions() as db:
        return int((await db.execute(select(func.count()).select_from(model))).scalar_one())


async def test_somebody_signed_out_reaches_none_of_it(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        answers = [
            await anonymous.get(PATH),
            await anonymous.post(PATH, json=_job()),
            await anonymous.get(f"{PATH}/1"),
            await anonymous.patch(f"{PATH}/1", json={"enabled": False}),
            await anonymous.delete(f"{PATH}/1"),
            await anonymous.post(f"{PATH}/1/run"),
            await anonymous.get(f"{PATH}/1/executions"),
        ]

    assert [answer.status_code for answer in answers] == [401] * len(answers)


async def test_a_created_task_shows_when_it_runs_next(live):
    owner = await live.signed_in("owner")

    made = await owner.post(PATH, json=_job())
    listed = await owner.get(PATH)

    assert made.status_code == 201, made.text[:300]
    body = made.json()
    assert body["enabled"] is True and body["last_run"] is None
    assert body["next_run_at"] is not None and body["agent_kind"] == "claude-code"
    assert [item["id"] for item in listed.json()] == [body["id"]]


async def test_two_workers_answer_the_same_list(live):
    owner = await live.signed_in("owner")
    await owner.post(PATH, json=_job())

    answers = [await owner.get(PATH) for _ in range(12)]

    assert {answer.status_code for answer in answers} == {200}
    assert len({tuple(item["id"] for item in answer.json()) for answer in answers}) == 1


async def test_a_schedule_that_cannot_be_used_is_refused_and_changes_nothing(live):
    owner = await live.signed_in("owner")

    refused = [
        await owner.post(PATH, json=_job(cron="not cron")),
        await owner.post(PATH, json=_job(cron="0 0 31 2 *")),
        await owner.post(PATH, json=_job(cron="* * * * * */10")),
        await owner.post(PATH, json=_job(timezone="Mars/Olympus")),
        await owner.post(PATH, json=_job(name="")),
        await owner.post(PATH, json=_job(prompt="")),
        await owner.post(PATH, json=_job(agent_kind="gemini")),
        await owner.post(PATH, json=_job(project_id=0)),
    ]

    assert [answer.status_code for answer in refused] == [422] * len(refused)
    assert "not cron" not in refused[0].text
    assert await _count(live, ScheduleJob) == 0


async def test_somebody_elses_task_is_neither_listed_nor_readable_nor_changeable(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    made = (await owner.post(PATH, json=_job())).json()
    base = f"{PATH}/{made['id']}"

    assert (await stranger.get(PATH)).json() == []
    answers = [
        await stranger.get(base),
        await stranger.patch(base, json={"enabled": False}),
        await stranger.delete(base),
        await stranger.post(f"{base}/run"),
        await stranger.get(f"{base}/executions"),
    ]

    assert [answer.status_code for answer in answers] == [404] * len(answers)
    assert (await owner.get(base)).json()["enabled"] is True
    assert await _count(live, ScheduleExecution) == 0


async def test_the_same_name_twice_is_409_and_another_account_may_use_it(live):
    owner = await live.signed_in("owner")
    other = await live.signed_in("other")
    await owner.post(PATH, json=_job())

    again = await owner.post(PATH, json=_job(cron="0 10 * * *"))
    elsewhere = await other.post(PATH, json=_job())

    assert again.status_code == 409
    assert elsewhere.status_code == 201
    assert await _count(live, ScheduleJob) == 2


async def test_a_project_task_needs_a_project_the_caller_may_write_in(live):
    owner = await live.signed_in("owner")
    project = await owner.post("/api/v1/projects", json={"name": "plans", "visibility": "private"})
    assert project.status_code == 201, project.text[:300]
    outsider = await live.signed_in("outsider")

    inside = await owner.post(PATH, json=_job(project_id=project.json()["id"]))
    outside = await outsider.post(PATH, json=_job(project_id=project.json()["id"]))

    assert inside.status_code == 201, inside.text[:300]
    assert outside.status_code == 422
    assert await _count(live, ScheduleJob) == 1


async def test_a_task_is_switched_off_and_on_and_the_switch_off_is_recorded(live):
    owner = await live.signed_in("owner")
    made = (await owner.post(PATH, json=_job())).json()
    base = f"{PATH}/{made['id']}"

    off = await owner.patch(base, json={"enabled": False})
    on = await owner.patch(base, json={"enabled": True})

    assert off.status_code == 200 and off.json()["enabled"] is False and off.json()["next_run_at"] is None
    assert off.json()["disabled_reason"] == "disabled_by_owner"
    assert on.json()["enabled"] is True and on.json()["disabled_reason"] is None
    assert on.json()["last_triggered_at"] is not None
    async with live.sessions() as db:
        events = (await db.execute(select(ScheduleDisableEvent.source, ScheduleDisableEvent.reason))).all()
    assert [(row.source, row.reason) for row in events] == [("user", "disabled_by_owner")]


async def test_a_change_to_the_schedule_is_checked_and_a_bad_one_changes_nothing(live):
    owner = await live.signed_in("owner")
    made = (await owner.post(PATH, json=_job())).json()
    base = f"{PATH}/{made['id']}"

    refused = await owner.patch(base, json={"cron": "nonsense"})
    nulled = await owner.patch(base, json={"prompt": None})
    changed = await owner.patch(base, json={"cron": "30 8 * * 1-5", "prompt": "Weekly report"})

    assert refused.status_code == 422 and nulled.status_code == 422
    assert changed.status_code == 200
    assert changed.json()["cron"] == "30 8 * * 1-5" and changed.json()["prompt"] == "Weekly report"


async def test_run_now_queues_a_run_that_the_task_list_then_shows(live):
    owner = await live.signed_in("owner")
    made = (await owner.post(PATH, json=_job())).json()
    base = f"{PATH}/{made['id']}"

    queued = await owner.post(f"{base}/run")
    runs = await owner.get(f"{base}/executions")
    listed = await owner.get(PATH)

    assert queued.status_code == 202
    assert queued.json()["status"] == "queued" and queued.json()["tick"].startswith("manual:")
    assert [run["id"] for run in runs.json()] == [queued.json()["id"]]
    assert listed.json()[0]["last_run"]["id"] == queued.json()["id"]


async def test_a_deleted_task_is_gone_and_its_name_is_free_again(live):
    owner = await live.signed_in("owner")
    made = (await owner.post(PATH, json=_job())).json()

    gone = await owner.delete(f"{PATH}/{made['id']}")
    again = await owner.delete(f"{PATH}/{made['id']}")
    reused = await owner.post(PATH, json=_job())

    assert gone.status_code == 204 and again.status_code == 404
    assert (await owner.get(f"{PATH}/{made['id']}")).status_code == 404
    assert reused.status_code == 201


async def _scoped_key(live, client: httpx.AsyncClient, username: str) -> str:
    async with live.sessions() as db:
        await db.execute(update(User).where(User.username == username).values(email_verified=True))
        await db.commit()
    made = await client.post("/api/v1/api-keys/", json={"name": "scoped", "permissions": []})
    assert made.status_code == 201, made.text[:300]

    return str(made.json()["api_key"])


async def test_a_scoped_key_may_read_but_not_write(live):
    owner = await live.signed_in("owner")
    made = (await owner.post(PATH, json=_job())).json()
    key = await _scoped_key(live, owner, "owner")
    base = f"{PATH}/{made['id']}"

    async with httpx.AsyncClient(base_url=live.base, timeout=30, headers={"X-API-Key": key}) as keyed:
        read = await keyed.get(PATH)
        writes = [
            await keyed.post(PATH, json=_job(name="more")),
            await keyed.patch(base, json={"enabled": False}),
            await keyed.delete(base),
            await keyed.post(f"{base}/run"),
        ]

    assert read.status_code == 200
    assert [write.status_code for write in writes] == [403] * len(writes)
    assert await _count(live, ScheduleJob) == 1
    assert await _count(live, ScheduleExecution) == 0
