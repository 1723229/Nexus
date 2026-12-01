"""The choices the chat client draws its pickers from, found by starting the provider's agent in a real API process."""

import httpx

from tests.e2e.conftest import api, headers  # noqa: F401 - the fixtures: an API process and its administrator's header


def test_the_models_are_the_ones_the_agent_offers(api, headers):  # noqa: F811
    listed = httpx.get(api + "/api/models", headers=headers, timeout=120)
    assert listed.status_code == 200, listed.text
    assert listed.json()["dsh"] == ["model-a", "model-b"]

    only = httpx.get(api + "/api/models", params={"endpoint": "dsh"}, headers=headers, timeout=120)
    assert set(only.json()) == {"dsh"}
    assert httpx.get(api + "/api/models", params={"endpoint": "claude-code"}, headers=headers, timeout=120).json() == {}


def test_the_reasoning_efforts_are_the_ones_the_agent_offers_for_every_model(api, headers):  # noqa: F811
    asked = httpx.get(api + "/api/endpoints/reasoning-capabilities", params={"endpoint": "dsh"}, headers=headers, timeout=120)
    assert asked.status_code == 200, asked.text
    body = asked.json()
    models = httpx.get(api + "/api/models", params={"endpoint": "dsh"}, headers=headers, timeout=120).json()["dsh"]
    assert set(body["capabilities"]["dsh"]) == set(models)
    for model in models:
        entry = body["capabilities"]["dsh"][model]
        assert entry["mandatory"] is False
        assert "" not in entry["efforts"] and "high" in entry["efforts"]
    assert body["expiresInMs"] == 300_000


def test_a_provider_that_is_not_enabled_offers_nothing(api, headers):  # noqa: F811
    asked = httpx.get(api + "/api/endpoints/reasoning-capabilities", params={"endpoint": "codex"}, headers=headers, timeout=120)
    assert asked.status_code == 200
    assert asked.json()["capabilities"] == {}
