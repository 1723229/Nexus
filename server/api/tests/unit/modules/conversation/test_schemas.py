"""What a conversation update accepts, and what the list item carries."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from src.modules.conversation.schemas import (
    ACP_AGENT_KIND,
    TAG_VALUE_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    AgentRead,
    ConversationPage,
    ConversationRead,
    ConversationUpdate,
)


def test_an_update_may_carry_only_the_title_or_only_the_tags():
    assert ConversationUpdate.model_validate({"title": " New name "}).model_dump(exclude_unset=True) == {"title": "New name"}
    assert ConversationUpdate.model_validate({"tags": {"pinned": "true"}}).model_dump(exclude_unset=True) == {
        "tags": {"pinned": "true"}
    }


def test_an_update_that_names_nothing_changes_nothing():
    assert ConversationUpdate.model_validate({}).model_dump(exclude_unset=True) == {}


@pytest.mark.parametrize("title", ["", "   ", "\t\n"])
def test_a_blank_title_is_refused(title: str):
    with pytest.raises(ValidationError):
        ConversationUpdate.model_validate({"title": title})


def test_a_title_is_held_to_its_length():
    assert ConversationUpdate.model_validate({"title": "x" * TITLE_MAX_LENGTH}).title == "x" * TITLE_MAX_LENGTH

    with pytest.raises(ValidationError):
        ConversationUpdate.model_validate({"title": "x" * (TITLE_MAX_LENGTH + 1)})


@pytest.mark.parametrize("field", ["title", "tags"])
def test_a_field_cannot_be_set_to_null(field: str):
    with pytest.raises(ValidationError, match="cannot be set to null"):
        ConversationUpdate.model_validate({field: None})


@pytest.mark.parametrize("key", ["Pinned", "pinned-flag", "pinned_flag", "pin ned", "", "é", "a.b"])
def test_a_tag_key_is_lowercase_letters_and_digits_only(key: str):
    with pytest.raises(ValidationError):
        ConversationUpdate.model_validate({"tags": {key: "true"}})


@pytest.mark.parametrize("key", ["pinned", "acpserver", "selectedbranch", "a1", "0"])
def test_the_keys_the_frontend_writes_are_accepted(key: str):
    assert ConversationUpdate.model_validate({"tags": {key: "v"}}).tags == {key: "v"}


def test_a_tag_value_is_held_to_its_length():
    assert ConversationUpdate.model_validate({"tags": {"k": "v" * TAG_VALUE_MAX_LENGTH}}).tags is not None

    with pytest.raises(ValidationError):
        ConversationUpdate.model_validate({"tags": {"k": "v" * (TAG_VALUE_MAX_LENGTH + 1)}})


def test_an_empty_tag_map_is_a_value_that_clears_every_tag():
    assert ConversationUpdate.model_validate({"tags": {}}).model_dump(exclude_unset=True) == {"tags": {}}


def test_text_no_column_can_hold_is_refused():
    with pytest.raises(ValidationError):
        ConversationUpdate.model_validate({"title": "a\x00b"})


def test_a_list_item_names_an_acp_agent_so_the_frontend_shows_the_adapter():
    item = ConversationRead(
        id="0e851eab-6fe3-4f89-8f87-0e2df18cd102",
        created_at=datetime(2026, 12, 3, tzinfo=UTC),
        execution_status="idle",
        can_write=True,
        can_move=True,
        agent=AgentRead(acp_server="claude-code", acp_model=None),
    )
    dumped = item.model_dump(mode="json")

    assert dumped["agent"] == {"kind": ACP_AGENT_KIND, "acp_server": "claude-code", "acp_model": None}
    assert dumped["workspace"] == {"working_dir": "/workspace"}
    assert dumped["tags"] == {}
    assert dumped["title"] is None
    assert ConversationPage(items=[item]).model_dump(mode="json")["next_page_id"] is None
