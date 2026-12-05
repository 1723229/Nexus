"""The engine request carries the persistent memory switch only when the caller turned it on."""

from typing import Any

from src.modules.conversation.launch import engine_request


def _body(model: str | None = None, **extra: Any) -> dict[str, Any]:
    return engine_request(
        conversation_id="c1",
        agent_kind="claude-code",
        model=model,
        tags={"acpserver": "claude-code"},
        secrets={},
        **extra,
    )


def test_without_the_switch_the_agent_settings_hold_no_agent_context():
    assert "agent_context" not in _body()["agent_settings"]


def test_leaving_the_switch_out_is_the_same_as_turning_it_off():
    assert _body() == _body(memory=False)


def test_the_switch_adds_load_memory_and_nothing_else_to_the_agent_settings():
    off = _body()["agent_settings"]
    on = _body(memory=True)["agent_settings"]

    assert on["agent_context"] == {"load_memory": True}
    assert {key: value for key, value in on.items() if key != "agent_context"} == off


def test_the_switch_leaves_the_model_and_the_rest_of_the_body_alone():
    off = _body(model="a-model")
    on = _body(model="a-model", memory=True)

    assert on["agent_settings"]["acp_model"] == "a-model"
    assert {key: value for key, value in on.items() if key != "agent_settings"} == {
        key: value for key, value in off.items() if key != "agent_settings"
    }
