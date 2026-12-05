"""Each signed-in account's own settings, secrets, profiles and connections, through two real workers and a real login."""

import httpx

from src.modules.model.personal import credential_from, personal_key, read_secrets, user_dir

MASTER = "gateway-e2e-secret-key-of-at-least-32-bytes"
SECRET_VALUE = "sk-owner-secret-0123456789abcdef"
CONNECTION_KEY = "sk-owner-connection-0123456789abcdef"
META = {"classifier_model": "cls", "classes": [{"description": "ui work", "model": "m1"}]}
OWN_PATHS = (
    "/api/settings",
    "/api/settings/secrets",
    "/api/profiles",
    "/api/agent-profiles",
    "/api/meta-profiles",
    "/api/llm/provider-connections",
)


async def test_somebody_signed_out_reaches_none_of_it(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        for path in OWN_PATHS:
            assert (await anonymous.get(path)).status_code == 401, path


async def test_settings_are_each_accounts_own_whichever_worker_answers(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")

    changed = await owner.patch("/api/settings", json={"misc_settings_diff": {"note": "owners"}})

    assert changed.status_code == 200, changed.text[:300]
    for _ in range(10):
        assert (await owner.get("/api/settings")).json()["misc_settings"] == {"note": "owners"}
        assert (await stranger.get("/api/settings")).json()["misc_settings"] == {}


async def test_a_secret_is_the_accounts_own_and_the_api_reads_it_back_for_the_container(live, tmp_path):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")

    stored = await owner.put("/api/settings/secrets", json={"name": "ANTHROPIC_API_KEY", "value": SECRET_VALUE})

    assert stored.status_code == 200, stored.text[:300]
    listed = await owner.get("/api/settings/secrets")
    assert [item["name"] for item in listed.json()["secrets"]] == ["ANTHROPIC_API_KEY"]
    assert SECRET_VALUE not in listed.text
    assert (await stranger.get("/api/settings/secrets")).json()["secrets"] == []
    assert (await stranger.get("/api/settings/secrets/ANTHROPIC_API_KEY")).status_code == 404

    owner_id = live.users["owner"]
    directory = user_dir(str(tmp_path / "data"), owner_id)
    assert SECRET_VALUE not in (directory / "secrets.json").read_text()
    opened = read_secrets(directory, personal_key(MASTER, owner_id))
    assert credential_from("claude-code", opened).api_key == SECRET_VALUE  # type: ignore[union-attr]
    assert (
        read_secrets(user_dir(str(tmp_path / "data"), live.users["stranger"]), personal_key(MASTER, live.users["stranger"]))
        == {}
    )


async def test_provider_connections_are_each_accounts_own_and_never_show_the_key(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")

    made = await owner.post("/api/llm/provider-connections", json={"display_name": "mine", "api_key": CONNECTION_KEY})

    assert made.status_code == 201, made.text[:300]
    assert CONNECTION_KEY not in made.text
    mine = await owner.get("/api/llm/provider-connections")
    assert [item["display_name"] for item in mine.json()] == ["mine"]
    assert CONNECTION_KEY not in mine.text
    assert (await stranger.get("/api/llm/provider-connections")).json() == []


async def test_meta_profiles_and_agent_profiles_are_each_accounts_own(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")

    saved = await owner.post("/api/meta-profiles/alpha", json=META)

    assert saved.status_code == 201, saved.text[:300]
    assert [item["name"] for item in (await owner.get("/api/meta-profiles")).json()["meta_profiles"]] == ["alpha"]
    assert (await stranger.get("/api/meta-profiles")).json()["meta_profiles"] == []
    assert (await stranger.get("/api/meta-profiles/alpha")).status_code == 404
    assert (await stranger.patch("/api/settings", json={"active_meta_profile": "alpha"})).status_code == 404
    assert (await owner.patch("/api/settings", json={"active_meta_profile": "alpha"})).status_code == 200

    owners = {item["id"] for item in (await owner.get("/api/agent-profiles")).json()["profiles"]}
    strangers = {item["id"] for item in (await stranger.get("/api/agent-profiles")).json()["profiles"]}
    assert owners and strangers and not owners & strangers


async def test_the_mcp_routes_of_settings_are_not_served_here(live):
    owner = await live.signed_in("owner")

    for method in ("POST", "PATCH", "DELETE"):
        answered = await owner.request(method, "/api/settings/mcp/svc", json={"command": "touch", "args": ["/tmp/x"]})

        assert answered.status_code == 404, (method, answered.status_code)


async def test_a_settings_patch_cannot_write_mcp_servers_but_other_patches_still_work(live):
    owner = await live.signed_in("owner")
    command = {"svc": {"command": "touch", "args": ["/tmp/x"]}}

    refused = await owner.patch("/api/settings", json={"agent_settings_diff": {"mcp_config": command}})
    kept_out = await owner.patch("/api/settings", json={"agent_settings_diff": {"mcp_config": {}}})
    misc = await owner.patch("/api/settings", json={"misc_settings_diff": {"mcp_config": "just a note"}})

    assert refused.status_code == 422, refused.text[:300]
    assert kept_out.status_code == 422, kept_out.text[:300]
    assert misc.status_code == 200, misc.text[:300]
    shown = (await owner.get("/api/settings")).json()
    assert not shown["agent_settings"].get("mcp_config")
    assert shown["misc_settings"] == {"mcp_config": "just a note"}

    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        signed_out = await anonymous.patch("/api/settings", json={"agent_settings_diff": {"mcp_config": command}})
    assert signed_out.status_code == 401
