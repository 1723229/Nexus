import pytest
from litellm.types.llms.openai import ResponsesAPIResponse
from litellm.types.utils import ModelResponse

from nexus.sdk.llm import LLMResponse, Message, TextContent
from nexus.sdk.llm.utils.metrics import MetricsSnapshot


@pytest.mark.parametrize("style", ["chat", "responses"])
@pytest.mark.parametrize("end_turn", [None, False, True])
def test_provider_response_round_trip_retains_properties(style, end_turn):
    if style == "chat":
        raw = ModelResponse(id="chat-qa", model="qa", choices=[], created=1)
    else:
        raw = ResponsesAPIResponse(
            id="response-qa", model="qa", created_at=1, object="response", output=[],
            parallel_tool_calls=False, tool_choice="auto", tools=[],
        )
    if end_turn is not None:
        raw.end_turn = end_turn
    reply = LLMResponse(
        message=Message(role="assistant", content=[TextContent(text="ready")]),
        metrics=MetricsSnapshot(
            model_name="qa", accumulated_cost=0.0, max_budget_per_task=None, accumulated_token_usage=None,
        ),
        raw_response=raw,
    )
    restored = LLMResponse.model_validate_json(reply.model_dump_json())
    assert type(restored.raw_response) is type(raw)
    assert restored.id == reply.id
    assert restored.message == reply.message
    assert restored.continues_turn is (end_turn is False)
