"""The administrator's default credential, read from a real Postgres and opened."""

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.model.defaults import UnreadableEndpointError, default_credential
from src.modules.model.models import ModelEndpoint
from src.modules.model.resolver import DEFAULT, PERSONAL, Credential, resolve
from src.modules.model.sealing import seal

pytestmark = pytest.mark.asyncio

MASTER = "defaults-test-master-key-of-at-least-32-bytes"
KEY = "sk-platform-0123456789abcdef"
URL = "https://platform.example/v1"


async def an_endpoint(
    db: AsyncSession,
    user: int,
    name: str,
    *,
    agent_kind: str = "claude-code",
    master: str = MASTER,
    base_url: str = URL,
    **fields: Any,
) -> ModelEndpoint:
    row = ModelEndpoint(
        agent_kind=agent_kind,
        name=name,
        base_url=base_url,
        api_key_ciphertext=seal(master, KEY),
        created_by=user,
        **fields,
    )
    db.add(row)
    await db.commit()

    return row


async def test_the_enabled_default_is_read_and_opened(db_session: AsyncSession, test_user: dict):
    await an_endpoint(db_session, test_user["id"], "platform", is_default=True, default_model="platform-model")

    found = await default_credential(db_session, "claude-code", MASTER)

    assert found == Credential(api_key=KEY, base_url=URL, model="platform-model")


async def test_no_row_means_no_default(db_session: AsyncSession):
    assert await default_credential(db_session, "claude-code", MASTER) is None


async def test_a_row_that_is_not_the_default_is_not_used(db_session: AsyncSession, test_user: dict):
    await an_endpoint(db_session, test_user["id"], "spare")

    assert await default_credential(db_session, "claude-code", MASTER) is None


async def test_a_disabled_default_is_not_used(db_session: AsyncSession, test_user: dict):
    await an_endpoint(db_session, test_user["id"], "off", is_default=True, enabled=False)

    assert await default_credential(db_session, "claude-code", MASTER) is None


async def test_the_default_of_another_adapter_is_not_used(db_session: AsyncSession, test_user: dict):
    await an_endpoint(db_session, test_user["id"], "codex-default", agent_kind="codex", is_default=True)

    assert await default_credential(db_session, "claude-code", MASTER) is None
    assert (await default_credential(db_session, "codex", MASTER)) is not None


async def test_each_adapter_reads_its_own_default(db_session: AsyncSession, test_user: dict):
    await an_endpoint(db_session, test_user["id"], "claude-default", is_default=True, default_model="claude-model")
    await an_endpoint(
        db_session, test_user["id"], "codex-default", agent_kind="codex", is_default=True, default_model="codex-model"
    )

    claude = await default_credential(db_session, "claude-code", MASTER)
    codex = await default_credential(db_session, "codex", MASTER)

    assert (claude and claude.model, codex and codex.model) == ("claude-model", "codex-model")


async def test_a_wrong_master_key_is_an_error_that_names_the_endpoint_and_not_the_key(
    db_session: AsyncSession, test_user: dict
):
    await an_endpoint(db_session, test_user["id"], "platform", is_default=True)

    with pytest.raises(UnreadableEndpointError) as raised:
        await default_credential(db_session, "claude-code", MASTER + "x")

    assert "platform" in str(raised.value)
    assert KEY not in str(raised.value)


async def test_an_empty_endpoint_and_an_empty_model_read_as_none(db_session: AsyncSession, test_user: dict):
    await an_endpoint(db_session, test_user["id"], "bare", is_default=True, base_url="", default_model="")

    assert await default_credential(db_session, "claude-code", MASTER) == Credential(api_key=KEY)


async def test_the_default_is_used_when_the_caller_has_no_key_and_loses_to_one_that_does(
    db_session: AsyncSession, test_user: dict
):
    await an_endpoint(db_session, test_user["id"], "platform", is_default=True, default_model="platform-model")
    default = await default_credential(db_session, "claude-code", MASTER)

    alone = resolve("claude-code", None, default)
    over = resolve("claude-code", Credential(api_key="own-key"), default)

    assert alone.source == DEFAULT
    assert alone.secrets == {"ANTHROPIC_API_KEY": KEY, "ANTHROPIC_BASE_URL": URL}
    assert alone.model == "platform-model"
    assert over.source == PERSONAL
    assert over.secrets == {"ANTHROPIC_API_KEY": "own-key"}
