"""The prompt a turn sends: the request, artifact guidance, the files attached and the first-prompt suffix."""

import json

import pytest

from src.modules.conversation.models import ConversationMessage
from src.modules.session.artifacts import ARTIFACTS_PROMPT
from src.modules.session.attachments import Materialized
from src.modules.session.prompt import PromptData, attachments_note, compose_prompt, prompt_data

FILES = [Materialized(1, "a.txt", "a.txt", 3), Materialized(2, "a.txt", "a (2).txt", 4)]
SUFFIX = "<SKILLS>catalog</SKILLS>"


def message(text="Build a page", override=None, mode=None):
    return ConversationMessage(
        conversation_id=1,
        sequence=1,
        role="user",
        content=text,
        created_by=1,
        reasoning_override_json=override,
        artifacts_mode=mode,
    )


def effort_of(override):
    return prompt_data(message(override=json.dumps(override))).effort


def test_the_request_the_choice_and_the_mode_are_read_from_the_message():
    choice = {"key": "reasoning_effort", "value": "high"}

    data = prompt_data(message("Hello", json.dumps(choice), "shadcnui"))

    assert data == PromptData("Hello", choice, "shadcnui")
    assert data.effort == "high"


def test_a_message_with_no_choice_asks_for_no_effort():
    data = prompt_data(message())

    assert (data.reasoning_override, data.effort) == (None, None)


@pytest.mark.parametrize("stored", ["{not json", "[1, 2]", "null", "7"])
def test_a_choice_that_is_not_an_object_is_ignored(stored):
    data = prompt_data(message(override=stored))

    assert (data.reasoning_override, data.effort) == (None, None)


@pytest.mark.parametrize(
    ("override", "expected"),
    [({"value": "low"}, "low"), ({"value": ""}, ""), ({"value": 3}, "3"), ({"value": None}, None), ({}, None)],
)
def test_the_effort_is_the_value_of_the_choice_and_the_empty_string_is_one(override, expected):
    assert effort_of(override) == expected


def test_a_plain_request_is_sent_as_it_is():
    assert compose_prompt(prompt_data(message("Hello"))) == "Hello"


def test_artifact_guidance_comes_before_the_request():
    prompt = compose_prompt(prompt_data(message("Hello", mode="default")))

    assert prompt.startswith(ARTIFACTS_PROMPT)
    assert prompt.endswith("Hello")
    assert "User request:" in prompt


def test_a_custom_artifacts_mode_adds_no_guidance():
    assert compose_prompt(prompt_data(message("Hello", mode="custom"))) == "Hello"


def test_the_attached_files_are_named_by_their_names_in_the_workspace_after_the_request():
    prompt = compose_prompt(prompt_data(message("Read these")), files=FILES)

    lines = prompt.splitlines()
    assert lines[0] == "Read these"
    assert lines[-2:] == ["- a.txt", "- a (2).txt"]
    assert prompt.endswith(attachments_note(FILES))


def test_the_suffix_closes_the_prompt_after_the_request_and_the_files():
    prompt = compose_prompt(prompt_data(message("Go", mode="default")), files=FILES, suffix=SUFFIX)

    assert prompt.endswith(SUFFIX)
    assert prompt.index("User request:") < prompt.index("- a.txt") < prompt.index(SUFFIX)


def test_with_no_files_and_no_suffix_nothing_is_added():
    assert attachments_note([]) == ""
    assert compose_prompt(prompt_data(message("Go")), files=[], suffix="") == "Go"
