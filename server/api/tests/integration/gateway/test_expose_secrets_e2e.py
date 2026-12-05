"""X-Expose-Secrets through the full route layer: each account sees only its own settings, in the form it asks for."""

import base64
import hashlib

import httpx
from cryptography.fernet import Fernet, InvalidToken

from src.modules.model.personal import personal_key

MASTER = "gateway-e2e-secret-key-of-at-least-32-bytes"
LLM_KEY = "sk-llm-0123456789abcdef-owner"
HEADER = "X-Expose-Secrets"
REDACTED = "**********"


async def _store_llm_key(client: httpx.AsyncClient) -> None:
    changed = await client.patch(
        "/api/settings",
        json={"agent_settings_diff": {"llm": {"model": "test/model", "api_key": LLM_KEY}}},
    )
    assert changed.status_code == 200, changed.text[:300]


async def _llm_of(client: httpx.AsyncClient, mode: str | None) -> tuple[int, dict, str]:
    headers = {HEADER: mode} if mode is not None else {}
    answered = await client.get("/api/settings", headers=headers)
    body = answered.json() if answered.status_code == 200 else {}

    return answered.status_code, dict(body.get("agent_settings", {}).get("llm", {})), answered.text


async def test_without_the_header_the_key_is_redacted(live):
    owner = await live.signed_in("owner")
    await _store_llm_key(owner)

    status, llm, text = await _llm_of(owner, None)

    assert status == 200
    assert llm.get("api_key") == REDACTED
    assert LLM_KEY not in text


async def test_plaintext_gives_the_account_its_own_key_and_nobody_elses(live):
    owner = await live.signed_in("owner")
    stranger = await live.signed_in("stranger")
    await _store_llm_key(owner)

    own_status, own_llm, _ = await _llm_of(owner, "plaintext")
    other_status, other_llm, other_text = await _llm_of(stranger, "plaintext")

    assert own_status == 200
    assert own_llm.get("api_key") == LLM_KEY
    assert other_status == 200
    assert other_llm.get("api_key") != LLM_KEY
    assert LLM_KEY not in other_text


async def test_encrypted_is_not_the_key_and_opens_only_with_the_accounts_own_secret(live):
    owner = await live.signed_in("owner")
    await live.signed_in("stranger")
    await _store_llm_key(owner)

    status, llm, text = await _llm_of(owner, "encrypted")

    assert status == 200
    token = llm.get("api_key")
    assert isinstance(token, str)
    assert token.startswith("gAAAAA")
    assert LLM_KEY not in text

    def opener(user_id: int) -> Fernet:
        digest = hashlib.sha256(personal_key(MASTER, user_id).encode()).digest()
        return Fernet(base64.urlsafe_b64encode(digest))

    assert opener(live.users["owner"]).decrypt(token.encode()).decode() == LLM_KEY
    try:
        opener(live.users["stranger"]).decrypt(token.encode())
    except InvalidToken:
        pass
    else:
        raise AssertionError("another account's key opened the token")


async def test_an_unknown_mode_is_refused(live):
    owner = await live.signed_in("owner")

    for mode in ("everything", "yes", "plain"):
        status, _, text = await _llm_of(owner, mode)
        assert status == 400, (mode, text[:200])


async def test_a_signed_out_request_with_the_header_gets_nothing(live):
    owner = await live.signed_in("owner")
    await _store_llm_key(owner)

    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        answered = await anonymous.get("/api/settings", headers={HEADER: "plaintext"})

    assert answered.status_code == 401
    assert LLM_KEY not in answered.text
