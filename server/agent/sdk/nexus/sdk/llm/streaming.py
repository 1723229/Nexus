import asyncio
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING, Any

from nexus.sdk.llm._litellm import submodule


if TYPE_CHECKING:
    from litellm.types.utils import ModelResponseStream as LLMStreamChunk


# Keep the public alias available without importing LiteLLM for ACP-only callers.
def __getattr__(name: str) -> Any:
    if name == "LLMStreamChunk":
        return submodule("types.utils").ModelResponseStream
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


TokenCallbackType = Callable[["LLMStreamChunk"], None]
AsyncTokenCallbackType = Callable[["LLMStreamChunk"], Coroutine[Any, Any, None]]

# Accepts either sync or async token callbacks for async methods.
AnyTokenCallbackType = TokenCallbackType | AsyncTokenCallbackType


async def _invoke_token_callback(
    cb: AnyTokenCallbackType, chunk: "LLMStreamChunk"
) -> None:
    """Invoke a token callback, awaiting if it returns a coroutine.

    Handles both plain coroutine functions **and** callable objects
    whose ``__call__`` is async (``asyncio.iscoroutinefunction`` does
    not detect the latter).
    """
    result = cb(chunk)  # type: ignore[arg-type]
    if asyncio.iscoroutine(result):
        await result
