"""Account preferences are isolated and cannot change execution settings."""


async def test_the_memory_preference_is_per_account(live):
    owner = await live.signed_in("owner")
    other = await live.signed_in("other")
    change = {"agent_settings_diff": {"agent_context": {"load_memory": True}}}
    assert (await owner.patch("/api/settings", json=change)).status_code == 200
    assert (await owner.get("/api/settings")).json()["agent_settings"] == {"agent_context": {"load_memory": True}}
    assert (await other.get("/api/settings")).json()["agent_settings"] == {"agent_context": {"load_memory": False}}
    forbidden_updates: tuple[dict[str, object], ...] = (
        {"active_profile": "x"},
        {"agent_settings_diff": {"acp_server": "codex"}},
        {"agent_settings_diff": {"mcp_config": {}}},
    )
    for forbidden in forbidden_updates:
        assert (await owner.patch("/api/settings", json=forbidden)).status_code == 422
    assert (await owner.get("/api/settings/secrets")).status_code == 404
