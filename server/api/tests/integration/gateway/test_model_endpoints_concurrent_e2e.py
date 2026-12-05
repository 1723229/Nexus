"""Model endpoints written at the same moment through two real workers: nobody gets a 500, the one-default rule holds."""

import asyncio

from sqlalchemy import select

from src.modules.model.models import ModelEndpoint

PATH = "/api/model-endpoints"
KEY = "sk-admin-0123456789abcdef"
WRITERS = 8


def _body(name: str, agent_kind: str = "claude-code", **more) -> dict:
    return {"agent_kind": agent_kind, "name": name, "api_key": KEY, **more}


async def _rows(live) -> list[ModelEndpoint]:
    async with live.sessions() as db:
        return list((await db.execute(select(ModelEndpoint).order_by(ModelEndpoint.id))).scalars())


async def test_many_endpoints_made_default_together_leave_exactly_one_default(live):
    admin = await live.signed_in("admin", superuser=True)

    answers = await asyncio.gather(
        *[admin.post(PATH, json=_body(f"endpoint-{index}", is_default=True)) for index in range(WRITERS)]
    )

    assert [answer.status_code for answer in answers] == [201] * WRITERS, [a.text[:120] for a in answers]
    rows = await _rows(live)
    assert len(rows) == WRITERS
    assert [row.name for row in rows if row.is_default and row.agent_kind == "claude-code"] != []
    assert len([row for row in rows if row.is_default and row.agent_kind == "claude-code"]) == 1


async def test_the_same_name_made_together_is_made_once_and_refused_for_the_rest(live):
    admin = await live.signed_in("admin", superuser=True)

    answers = await asyncio.gather(*[admin.post(PATH, json=_body("shared-name")) for _ in range(WRITERS)])

    codes = sorted(answer.status_code for answer in answers)
    assert codes == [201] + [409] * (WRITERS - 1), [a.text[:120] for a in answers]
    assert len(await _rows(live)) == 1


async def test_existing_endpoints_moved_to_default_together_leave_exactly_one(live):
    admin = await live.signed_in("admin", superuser=True)
    ids = []
    for index in range(WRITERS):
        made = await admin.post(PATH, json=_body(f"endpoint-{index}"))
        assert made.status_code == 201, made.text[:200]
        ids.append(made.json()["id"])

    answers = await asyncio.gather(*[admin.patch(f"{PATH}/{item}", json={"is_default": True}) for item in ids])

    assert [answer.status_code for answer in answers] == [200] * WRITERS, [a.text[:120] for a in answers]
    defaults = [row for row in await _rows(live) if row.is_default]
    assert len(defaults) == 1
