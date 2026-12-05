"""A key that was sealed under another SECRET_KEY is said so, with what to do, not answered with a 500.

Nothing here reaches a container: the keys are read, and refused, before anything is reserved or started.
"""

from pathlib import Path
from typing import Any, cast

import pytest
from nexus.agent_server.persistence.store import FileSecretsStore
from nexus.sdk.utils.cipher import Cipher
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.conversation.creation import Provisioning, create
from src.modules.conversation.exceptions import PersonalCredentialsUnreadableError, PlatformCredentialsUnreadableError
from src.modules.conversation.models import Conversation
from src.modules.conversation.schemas import ConversationCreate
from src.modules.model.models import ModelEndpoint
from src.modules.model.personal import personal_key, user_dir
from src.modules.model.sealing import seal
from src.modules.sandbox.driver import SandboxDriver

pytestmark = pytest.mark.asyncio

OLD = "the-old-secret-key-of-at-least-32-bytes"
NEW = "the-new-secret-key-of-at-least-32-bytes"


def _config(tmp_path: Path) -> Provisioning:
    return Provisioning(image="unused:latest", data_dir=str(tmp_path), master_key=NEW, max_live=50, max_per_user=50)


async def _create(db: AsyncSession, user: int, tmp_path: Path) -> str:
    """Starts a conversation with nothing to start it with: the keys are refused before either is used."""
    nothing = cast(Any, None)
    return await create(
        db,
        user,
        ConversationCreate(tags={"acpserver": "claude-code"}),
        driver=cast(SandboxDriver, nothing),
        config=_config(tmp_path),
        client=nothing,
    )


async def _no_conversations(db: AsyncSession) -> bool:
    return int((await db.execute(select(func.count()).select_from(Conversation))).scalar_one()) == 0


async def test_a_personal_key_sealed_under_the_old_key_is_refused_with_what_to_do(
    db_session: AsyncSession, test_user: dict, tmp_path
):
    user = test_user["id"]
    store = FileSecretsStore(persistence_dir=user_dir(str(tmp_path), user), cipher=Cipher(personal_key(OLD, user)))
    store.set_secret("ANTHROPIC_API_KEY", "sk-personal-0123456789abcdef")

    with pytest.raises(PersonalCredentialsUnreadableError) as refused:
        await _create(db_session, user, tmp_path)

    assert "Settings" in (refused.value.public_detail or "")
    assert "sk-personal" not in str(refused.value)
    assert await _no_conversations(db_session)


async def test_a_default_key_sealed_under_the_old_key_is_refused_for_everyone_with_who_can_fix_it(
    db_session: AsyncSession, test_user: dict, tmp_path
):
    user = test_user["id"]
    db_session.add(
        ModelEndpoint(
            agent_kind="claude-code",
            name="platform",
            base_url="https://platform.example/v1",
            api_key_ciphertext=seal(OLD, "sk-platform-0123456789abcdef"),
            created_by=user,
            is_default=True,
        )
    )
    await db_session.commit()

    with pytest.raises(PlatformCredentialsUnreadableError) as refused:
        await _create(db_session, user, tmp_path)

    assert "administrator" in (refused.value.public_detail or "")
    assert "sk-platform" not in str(refused.value)
    assert await _no_conversations(db_session)
