"""Conversation creation accepts public inputs and rejects client-supplied execution settings."""

import uuid

import pytest
from pydantic import ValidationError

from src.modules.common.utils.error_handler import map_exception
from src.modules.conversation.exceptions import (
    ConversationIdTakenError,
    NoModelCredentialError,
    SandboxLimitReachedError,
    SandboxStartFailedError,
)
from src.modules.conversation.schemas import ConversationCreate


@pytest.mark.parametrize("tag", ["acpserver", "agentkind", "acpmodel", "executor", "agentprofileid", "agentprofilerevision"])
def test_execution_metadata_cannot_be_supplied_as_public_tags(tag):
    with pytest.raises(ValidationError):
        ConversationCreate(tags={tag: "client-choice"})


def test_tags_and_selections_are_optional_public_inputs():
    created = ConversationCreate()
    assert created.project_id is None and created.sandbox_profile_id is None
    assert created.tags == {} and created.skill_selections == [] and created.mcp_selections == []
    assert ConversationCreate(tags={"pinned": "true"}).tags == {"pinned": "true"}


def test_tags_are_held_to_the_same_rules_as_an_update():
    assert ConversationCreate(tags={"note": "v" * 256}).tags == {"note": "v" * 256}
    for tags in ({"Bad-Key": "x"}, {"note": "v" * 257}):
        with pytest.raises(ValidationError):
            ConversationCreate(tags=tags)


@pytest.mark.parametrize(
    "field",
    [
        "executor_id",
        "model",
        "agent_kind",
        "agent_profile_id",
        "agent_launch_additions",
        "workspace",
        "client_tools",
        "confirmation_policy",
        "tool_module_qualnames",
        "plugins",
        "hook_config",
        "worktree",
        "parent_conversation_id",
        "security_analyzer",
        "user_id",
    ],
)
def test_engine_owned_fields_are_refused(field):
    with pytest.raises(ValidationError) as error:
        ConversationCreate.model_validate({field: "client-value"})
    assert any(problem["loc"] == (field,) and problem["type"] == "extra_forbidden" for problem in error.value.errors())


def test_a_chosen_id_must_be_a_uuid_and_none_is_allowed():
    chosen = uuid.uuid4()
    assert ConversationCreate.model_validate({"conversation_id": str(chosen)}).conversation_id == chosen
    assert ConversationCreate().conversation_id is None
    with pytest.raises(ValidationError):
        ConversationCreate.model_validate({"conversation_id": "not-a-uuid"})


@pytest.mark.parametrize("field", ["project_id", "sandbox_profile_id"])
def test_optional_ids_accept_null_or_positive_integers(field):
    for value in (None, 7):
        assert ConversationCreate.model_validate({field: value}).model_dump()[field] == value
    for value in (0, -1):
        with pytest.raises(ValidationError) as rejected:
            ConversationCreate.model_validate({field: value})
        assert rejected.value.errors()[0]["loc"] == (field,)


@pytest.mark.parametrize("field", ["skill_selections", "mcp_selections"])
def test_each_resource_selection_list_accepts_at_most_one_hundred_version_pins(field):
    pins = [{"resource_id": number, "version_id": number + 100} for number in range(1, 101)]
    assert ConversationCreate.model_validate({field: pins}).model_dump()[field] == pins
    with pytest.raises(ValidationError) as rejected:
        ConversationCreate.model_validate({field: [*pins, {"resource_id": 101, "version_id": 201}]})
    assert rejected.value.errors()[0]["type"] == "too_long"


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ConversationIdTakenError(""), 409),
        (NoModelCredentialError(""), 422),
        (SandboxLimitReachedError(""), 429),
        (SandboxStartFailedError(""), 503),
    ],
)
def test_each_create_failure_answers_the_status_it_names(error, status):
    answered = map_exception(error)

    assert answered.status_code == status
    assert answered.detail == type(error).public_detail
