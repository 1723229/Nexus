"""The requests that cost something outside the API share one budget per account, through two real workers.

Only those are limited. Reading lists, the gateway and the chat's own traffic must not be cut off by it.
"""

import pytest

BUDGET = 3
SERVER = {"type": "http", "url": "https://mcp.example.invalid/mcp"}


@pytest.fixture(autouse=True)
def small_budget(monkeypatch):
    """Set before the ``live`` fixture starts the workers, which read it from their environment."""
    monkeypatch.setenv("COSTLY_RATE_LIMIT_LIMIT", str(BUDGET))
    monkeypatch.setenv("COSTLY_RATE_LIMIT_PERIOD", "60")


async def test_an_account_that_spends_its_budget_is_told_to_wait_and_for_how_long(live):
    owner = await live.signed_in("owner")

    answers = [(await owner.post("/api/mcp/test", json={"server": SERVER})) for _ in range(BUDGET + 2)]

    assert [answer.status_code for answer in answers[:BUDGET]] == [422] * BUDGET
    assert [answer.status_code for answer in answers[BUDGET:]] == [429, 429]
    assert int(answers[-1].headers["retry-after"]) > 0


async def test_spending_it_on_one_route_spends_it_for_the_others_that_cost_the_same(live):
    owner = await live.signed_in("owner")
    for _ in range(BUDGET):
        await owner.post("/api/mcp/test", json={"server": SERVER})

    created = await owner.post("/api/conversations", json={"tags": {"acpserver": "claude-code"}})

    assert created.status_code == 429


async def test_reading_is_never_counted_against_it(live):
    owner = await live.signed_in("owner")
    for _ in range(BUDGET + 2):
        await owner.post("/api/mcp/test", json={"server": SERVER})

    for path in ("/api/conversations/search?limit=5", "/api/mcp/servers", "/api/model-endpoints/status"):
        assert [(await owner.get(path)).status_code for _ in range(BUDGET + 5)] == [200] * (BUDGET + 5), path


async def test_another_account_has_a_budget_of_its_own(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    for _ in range(BUDGET + 1):
        await owner.post("/api/mcp/test", json={"server": SERVER})

    answered = await stranger.post("/api/mcp/test", json={"server": SERVER})

    assert answered.status_code == 422


async def test_a_profile_validation_of_the_engines_own_route_is_counted_too(live):
    owner = await live.signed_in("owner")
    answers = [(await owner.post("/api/profiles/none/validate", json={})).status_code for _ in range(BUDGET + 2)]

    assert answers[-1] == 429
    assert 429 not in answers[:BUDGET]
