"""LLMResponse type for LLM completion responses.

This module provides the LLMResponse type that wraps LLM completion responses
with Nexus-native types, eliminating the need for consumers to work directly
with LiteLLM types.
"""

import warnings
from collections.abc import Mapping
from functools import cache
from typing import TYPE_CHECKING, Any, ClassVar

from pydantic import BaseModel, ConfigDict, TypeAdapter, field_validator

from nexus.sdk.llm._litellm import submodule
from nexus.sdk.llm.message import Message
from nexus.sdk.llm.utils.metrics import MetricsSnapshot


# Pydantic builds the field before LiteLLM is needed. Mappings are validated
# against the original provider types when a response is actually deserialized.
if TYPE_CHECKING:
    from litellm import ResponsesAPIResponse
    from litellm.types.utils import ModelResponse

    RawResponse = ModelResponse | ResponsesAPIResponse
else:
    RawResponse = Any


# Suppress Pydantic serializer warnings from litellm
# These warnings occur when Pydantic serializes litellm's ModelResponse objects
# that have mismatched field counts, which is expected behavior in litellm
warnings.filterwarnings("ignore", message="Pydantic serializer warnings")


__all__ = ["LLMResponse"]


@cache
def _raw_response_adapter() -> TypeAdapter[RawResponse]:
    chat = submodule("types.utils").ModelResponse
    responses = submodule("types.llms.openai").ResponsesAPIResponse
    return TypeAdapter(responses | chat)


class LLMResponse(BaseModel):
    """Result of an LLM completion request.

    This type provides a clean interface for LLM completion results, exposing
    only Nexus-native types to consumers while preserving access to the
    raw LiteLLM response for internal use.

    Attributes:
        message: The completion message converted to Nexus Message type
        metrics: Snapshot of metrics from the completion request
        raw_response: The original LiteLLM response (ModelResponse or
            ResponsesAPIResponse) for internal use
    """

    message: Message
    metrics: MetricsSnapshot
    raw_response: RawResponse

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True)

    @field_validator("raw_response", mode="before")
    @classmethod
    def _restore_raw_response(cls, value: Any) -> Any:
        if isinstance(value, Mapping):
            return _raw_response_adapter().validate_python(value)
        return value

    @property
    def continues_turn(self) -> bool:
        """Whether the provider explicitly marked this reply nonfinal."""
        return (self.raw_response.model_extra or {}).get("end_turn") is False

    @property
    def id(self) -> str:
        """Get the response ID from the underlying LLM response.

        This property provides a clean interface to access the response ID,
        supporting both completion mode (ModelResponse) and response API modes
        (ResponsesAPIResponse).

        Returns:
            The response ID from the LLM response
        """
        return self.raw_response.id
