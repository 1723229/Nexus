"""What the pinned dsh reports, read through the contract layer.  The payloads are the ones dsh sent in the probe."""

import json

import acp
from acp.schema import NewSessionResponse

from src.infrastructure.acp.contracts import (
    LOAD,
    RESUME,
    OptionValue,
    SessionOptions,
    describe,
    read_features,
    read_session_options,
)

MODEL = '["platform","deepseek-v4.1-flash-1017"]'

DSH_INITIALIZE = {
    "protocolVersion": 1,
    "agentCapabilities": {
        "loadSession": False,
        "promptCapabilities": {"image": False, "audio": False, "embeddedContext": False},
        "mcpCapabilities": {"http": True, "sse": False, "acp": False},
        "sessionCapabilities": {"list": {}, "resume": {}, "close": {}},
        "auth": {},
    },
    "authMethods": [],
    "agentInfo": {"name": "deepseek-harness-acp", "version": "0.0.1"},
}

DSH_NEW_SESSION = {
    "sessionId": "session-1",
    "configOptions": [
        {
            "id": "model",
            "name": "Model",
            "category": "model",
            "type": "select",
            "currentValue": MODEL,
            "options": [
                {"group": "platform", "name": "platform", "options": [{"value": MODEL, "name": "deepseek-v4.1-flash-1017"}]}
            ],
        },
        {
            "id": "reasoning_effort",
            "name": "Reasoning effort",
            "category": "thought_level",
            "type": "select",
            "currentValue": "",
            "options": [
                {"value": "", "name": "Provider default"},
                {"value": "off", "name": "Off"},
                {"value": "low", "name": "Low"},
                {"value": "high", "name": "High"},
                {"value": "max", "name": "Max"},
            ],
        },
    ],
}


def initialize(**capabilities):
    return acp.InitializeResponse.model_validate({**DSH_INITIALIZE, "agentCapabilities": capabilities})


def test_dsh_restores_sessions_through_resume_not_load():
    features = read_features(acp.InitializeResponse.model_validate(DSH_INITIALIZE))

    assert features.restore == RESUME
    assert features.close is True
    assert (features.mcp_http, features.mcp_sse) == (True, False)
    assert (features.additional_directories, features.system_prompt, features.image) == (False, False, False)


def test_load_is_used_only_when_resume_is_missing():
    assert read_features(initialize(loadSession=True)).restore == LOAD


def test_an_agent_that_offers_neither_cannot_restore():
    assert read_features(initialize()).restore is None


def test_model_options_are_found_by_category_and_their_groups_flattened():
    options = read_session_options(NewSessionResponse.model_validate(DSH_NEW_SESSION))

    assert options.model_option_id == "model"
    assert options.models == (OptionValue(MODEL, "deepseek-v4.1-flash-1017", "platform"),)
    assert options.current_model == MODEL


def test_the_empty_effort_value_is_kept_as_the_provider_default():
    options = read_session_options(NewSessionResponse.model_validate(DSH_NEW_SESSION))

    assert options.effort_option_id == "reasoning_effort"
    assert options.current_effort == ""
    assert tuple(value.value for value in options.efforts) == ("", "off", "low", "high", "max")
    assert options.efforts[0].name == "Provider default"


def test_a_session_without_config_options_offers_nothing():
    assert read_session_options(NewSessionResponse.model_validate({"sessionId": "x"})) == SessionOptions()


def test_plain_dicts_are_read_too_and_boolean_options_are_ignored():
    options = read_session_options(
        {
            "configOptions": [
                {"id": "model", "type": "select", "currentValue": "a", "options": [{"value": "a", "name": "A"}]},
                {"id": "flag", "type": "boolean", "currentValue": True},
            ]
        }
    )

    assert options.model_option_id == "model"
    assert options.models == (OptionValue("a", "A"),)
    assert options.effort_option_id is None


def test_the_description_is_plain_json_for_the_conversation_row():
    description = describe(
        acp.InitializeResponse.model_validate(DSH_INITIALIZE), NewSessionResponse.model_validate(DSH_NEW_SESSION)
    )

    stored = json.loads(json.dumps(description.as_dict()))

    assert stored["agent_name"] == "deepseek-harness-acp"
    assert stored["features"]["restore"] == RESUME
    assert stored["options"]["efforts"][0] == {"value": "", "name": "Provider default", "group": None}
