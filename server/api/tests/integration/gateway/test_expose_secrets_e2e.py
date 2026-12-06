"""The platform exposes preference fields, independent of the engine secret-exposure header."""

import httpx
import pytest


@pytest.mark.parametrize("mode", [None, "encrypted", "plaintext", "invalid"])
async def test_engine_secret_exposure_mode_never_changes_the_public_view(live, mode):
    owner = await live.signed_in("owner")
    header = {"X-Expose-Secrets": mode} if mode else {}
    result = await owner.patch("/api/settings", headers=header, json={"agent_settings_diff": {"llm": {"api_key": "test-only"}}})
    assert result.status_code == 422
    shown = await owner.get("/api/settings", headers=header)
    assert shown.status_code == 200
    assert shown.json()["agent_settings"] == {"agent_context": {"load_memory": False}}
    assert "test-only" not in shown.text
    async with httpx.AsyncClient(base_url=live.base) as guest:
        assert (await guest.get("/api/settings", headers=header)).status_code == 401
