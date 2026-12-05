"""Which credential an account would run on, through the full route layer, on two real workers and a real login."""

import httpx

PATH = "/api/model-endpoints/status"
KEY = "sk-personal-status-key-123"
ADMIN_KEY = "sk-admin-default-key-456"


def _by_kind(answer: httpx.Response) -> dict[str, dict]:
    return {item["agent_kind"]: item for item in answer.json()}


async def _default_endpoint(admin: httpx.AsyncClient, kind: str = "claude-code") -> None:
    made = await admin.post(
        "/api/model-endpoints",
        json={
            "agent_kind": kind,
            "name": f"default-{kind}",
            "base_url": "https://models.example.com/anthropic",
            "api_key": ADMIN_KEY,
            "default_model": "platform-model",
            "models": ["platform-model", "other-model"],
            "is_default": True,
        },
    )
    assert made.status_code == 201, made.text[:300]


async def test_somebody_signed_out_gets_nothing(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        answer = await anonymous.get(PATH)

    assert answer.status_code == 401


async def test_an_account_with_nothing_set_is_told_so_for_both_adapters(live):
    owner = await live.signed_in("owner")

    answer = await owner.get(PATH)

    assert answer.status_code == 200
    assert [item["agent_kind"] for item in answer.json()] == ["claude-code", "codex"]
    assert {item["source"] for item in answer.json()} == {"none"}


async def test_the_platform_default_shows_its_address_and_models_but_never_its_key(live):
    admin = await live.signed_in("admin", superuser=True)
    ordinary = await live.signed_in("ordinary")
    await _default_endpoint(admin)

    answer = await ordinary.get(PATH)
    claude = _by_kind(answer)["claude-code"]

    assert claude["source"] == "default"
    assert claude["base_url"] == "https://models.example.com/anthropic"
    assert claude["model"] == "platform-model" and claude["models"] == ["platform-model", "other-model"]
    assert _by_kind(answer)["codex"]["source"] == "none"
    assert ADMIN_KEY not in answer.text


async def test_the_accounts_own_key_wins_and_its_chosen_model_is_shown_and_the_key_is_not(live):
    admin = await live.signed_in("admin", superuser=True)
    owner = await live.signed_in("owner")
    await _default_endpoint(admin)
    stored = await owner.put("/api/settings/secrets", json={"name": "ANTHROPIC_API_KEY", "value": KEY})
    endpoint = await owner.put(
        "/api/settings/secrets", json={"name": "ANTHROPIC_BASE_URL", "value": "https://mine.example.com/anthropic"}
    )
    chosen = await owner.patch(
        "/api/settings",
        json={"agent_settings_diff": {"agent_kind": "acp", "acp_server": "claude-code", "acp_model": "my-model"}},
    )

    answer = await owner.get(PATH)
    claude = _by_kind(answer)["claude-code"]

    assert stored.status_code == 200 and endpoint.status_code == 200 and chosen.status_code == 200, chosen.text[:300]
    assert claude["source"] == "personal"
    assert claude["base_url"] == "https://mine.example.com/anthropic" and claude["model"] == "my-model"
    assert claude["models"] == []
    assert KEY not in answer.text and ADMIN_KEY not in answer.text


async def test_a_model_chosen_for_another_adapter_is_not_shown_for_this_one(live):
    owner = await live.signed_in("owner")
    await owner.put("/api/settings/secrets", json={"name": "ANTHROPIC_API_KEY", "value": KEY})
    await owner.patch(
        "/api/settings", json={"agent_settings_diff": {"agent_kind": "acp", "acp_server": "codex", "acp_model": "gpt-x"}}
    )

    claude = _by_kind(await owner.get(PATH))["claude-code"]

    assert claude["source"] == "personal" and claude["model"] is None


async def test_another_account_does_not_see_somebody_elses_key(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    await owner.put("/api/settings/secrets", json={"name": "ANTHROPIC_API_KEY", "value": KEY})

    assert _by_kind(await stranger.get(PATH))["claude-code"]["source"] == "none"
    assert _by_kind(await owner.get(PATH))["claude-code"]["source"] == "personal"


async def test_two_workers_give_the_same_answer(live):
    owner = await live.signed_in("owner")
    await owner.put("/api/settings/secrets", json={"name": "ANTHROPIC_API_KEY", "value": KEY})

    answers = [await owner.get(PATH) for _ in range(10)]

    assert {answer.status_code for answer in answers} == {200}
    assert len({answer.text for answer in answers}) == 1


async def test_the_model_page_keeps_one_model_per_adapter(live):
    owner = await live.signed_in("owner")
    await owner.put("/api/settings/secrets", json={"name": "ANTHROPIC_API_KEY", "value": KEY})
    await owner.put("/api/settings/secrets", json={"name": "OPENAI_API_KEY", "value": KEY})
    chosen = await owner.patch(
        "/api/settings", json={"misc_settings_diff": {"model_by_agent": {"claude-code": "model-a", "codex": "model-b"}}}
    )

    answer = _by_kind(await owner.get(PATH))

    assert chosen.status_code == 200, chosen.text[:300]
    assert answer["claude-code"]["model"] == "model-a" and answer["codex"]["model"] == "model-b"
