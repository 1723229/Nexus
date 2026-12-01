import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.interfaces.api.chat.common import message_payload
from src.interfaces.api.chat.conversations import edit_artifact
from src.modules.common.exceptions import ValidationError
from src.modules.conversation.artifacts import find_all_artifacts, replace_artifact_content
from src.modules.conversation.models import ConversationMessage
from src.modules.conversation.schemas import MessageCreate
from src.modules.conversation.service import ConversationService
from src.modules.session.artifacts import artifacts_mode_from_payload, artifacts_prompt, compose_artifact_prompt


def test_messages_store_the_librechat_artifacts_mode() -> None:
    message = MessageCreate(content="build a page", artifacts_mode="default")

    assert message.artifacts_mode == "default"
    assert "artifacts_mode" in ConversationMessage.__table__.columns


def test_message_payload_exposes_the_artifacts_mode() -> None:
    message = ConversationMessage(
        conversation_id=1,
        sequence=1,
        role="assistant",
        content=':::artifact{identifier="page" type="text/html" title="Page"}\n````\n<h1>Hi</h1>\n````\n:::',
        created_by=1,
    )
    message.artifacts_mode = "default"

    assert message_payload(message)["artifacts"] == "default"


def test_message_create_preserves_custom_artifacts_modes() -> None:
    message = MessageCreate(content="build a page", artifacts_mode="custom-renderer")

    assert message.artifacts_mode == "custom-renderer"


@pytest.mark.asyncio
async def test_conversation_service_persists_the_artifacts_mode(monkeypatch) -> None:
    service = ConversationService()
    monkeypatch.setattr(service, "get_for_user", AsyncMock())
    db = AsyncMock()
    db.add = MagicMock()
    db.scalar = AsyncMock(return_value=0)
    values = MessageCreate(content="build a page", artifacts_mode="default")

    await service.add_message(1, values, 1, db)

    saved = db.add.call_args.args[0]
    assert saved.artifacts_mode == "default"


@pytest.mark.asyncio
async def test_artifact_edit_uses_artifact_index_when_a_message_contains_multiple_artifacts(monkeypatch) -> None:
    text = """before
:::artifact{identifier=\"one\" type=\"text/markdown\" title=\"One\"}
````
first
````
:::
:::artifact{identifier=\"two\" type=\"text/markdown\" title=\"Two\"}
````
second
````
:::
after"""
    message = ConversationMessage(
        conversation_id=1,
        sequence=1,
        role="assistant",
        content=text,
        created_by=1,
        content_json=json.dumps([{"type": "text", "text": text}], ensure_ascii=False),
    )
    monkeypatch.setattr(ConversationService, "get_message", AsyncMock(return_value=message))
    db = AsyncMock()

    response = await edit_artifact(
        "message-1",
        SimpleNamespace(user_id=1),
        db,
        {"index": 1, "original": "second", "updated": "updated"},
    )

    assert "first" in response["text"]
    assert "updated" in response["text"]
    assert "second" not in response["text"]


@pytest.mark.asyncio
async def test_artifact_edit_rejects_a_stale_message_without_mutating_it(monkeypatch) -> None:
    text = """:::artifact{identifier=\"one\" type=\"text/markdown\" title=\"One\"}
````
original
````
:::"""
    message = ConversationMessage(
        conversation_id=1,
        sequence=1,
        role="assistant",
        content=text,
        created_by=1,
        content_json=json.dumps([{"type": "text", "text": text}], ensure_ascii=False),
    )
    monkeypatch.setattr(ConversationService, "get_message", AsyncMock(return_value=message))
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(rowcount=0)

    with pytest.raises(ValidationError, match="changed while editing"):
        await edit_artifact(
            "message-1",
            SimpleNamespace(user_id=1),
            db,
            {"index": 0, "original": "original", "updated": "updated"},
        )

    assert message.content == text
    db.rollback.assert_awaited_once()


def test_artifact_prompt_modes_match_librechat_payload_semantics() -> None:
    assert artifacts_mode_from_payload({"ephemeralAgent": {"artifacts": True}}) == "default"
    assert artifacts_mode_from_payload({"ephemeralAgent": {"artifacts": "shadcnui"}}) == "shadcnui"
    assert artifacts_mode_from_payload({"ephemeralAgent": {"artifacts": "custom-renderer"}}) == "custom-renderer"
    assert artifacts_mode_from_payload({"ephemeralAgent": {"artifacts": ""}}) is None
    assert ":::artifact" in artifacts_prompt("default")
    assert "Do not ask for confirmation" in artifacts_prompt("default")
    assert "components/ui" in artifacts_prompt("shadcnui")
    assert artifacts_prompt("custom-renderer") == ""
    assert compose_artifact_prompt("make it", "default", "skill context").endswith("User request:\nmake it")


def test_artifact_replacement_does_not_break_fences_when_updated_content_has_blank_lines() -> None:
    text = """:::artifact{identifier=\"example\" type=\"text/markdown\" title=\"Example\"}
```
ORIGINAL
```

:::
"""
    artifact = find_all_artifacts([{"type": "text", "text": text}], text)[0]

    updated = replace_artifact_content(artifact, "ORIGINAL", "UPDATED\n\n")

    assert updated is not None
    assert "UPDATED\n```\n\n:::" in updated
