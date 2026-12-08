from typing import TYPE_CHECKING, Any

from nexus.sdk.llm.auth import (
    OPENAI_CODEX_MODELS,
    CredentialStore,
    OAuthCredentials,
    OpenAISubscriptionAuth,
)
from nexus.sdk.llm.call_context import LLMCallContext
from nexus.sdk.llm.cleanup_profile import (
    CLEANUP_PROFILE_NAME,
    aclean_outward_text,
    clean_outward_text,
)
from nexus.sdk.llm.decision import (
    Choice,
    ChoiceAnswer,
    DecisionJSON,
    DecisionModel,
    DecisionReply,
    DecisionResult,
    DecisionUsage,
    Noul,
    NoulAnswer,
    NoulCriteria,
    Question,
    Score,
    ScoreAnswer,
)
from nexus.sdk.llm.fallback_strategy import FallbackStrategy
from nexus.sdk.llm.llm import LLM, LLM_PROFILE_SCHEMA_VERSION
from nexus.sdk.llm.llm_profile_store import (
    LLMProfileLoader,
    LLMProfileMutator,
    LLMProfileStore,
)
from nexus.sdk.llm.llm_registry import LLMRegistry, RegistryEvent
from nexus.sdk.llm.llm_response import LLMResponse
from nexus.sdk.llm.llm_session import LLMSession
from nexus.sdk.llm.message import (
    ImageContent,
    Message,
    MessageToolCall,
    ReasoningItemModel,
    RedactedThinkingBlock,
    TextContent,
    ThinkingBlock,
    content_to_str,
)
from nexus.sdk.llm.meta_profile_store import (
    MetaProfile,
    MetaProfileClass,
    MetaProfileLimitExceeded,
    MetaProfileStore,
)
from nexus.sdk.llm.router import (
    ModelRouteInfo,
    ModelRouterSelection,
    ModelRouterStatus,
    ModelRouterUpdateRequest,
    RouterLLM,
)
from nexus.sdk.llm.streaming import (
    AsyncTokenCallbackType,
    TokenCallbackType,
)
from nexus.sdk.llm.utils.metrics import Metrics, MetricsSnapshot, TokenUsage
from nexus.sdk.llm.utils.runtime_metadata import ModelRuntimeMetadata
from nexus.sdk.llm.utils.unverified_models import get_unverified_models
from nexus.sdk.llm.utils.verified_models import VERIFIED_MODELS


if TYPE_CHECKING:
    from nexus.sdk.llm.streaming import LLMStreamChunk
    from nexus.sdk.llm.utils.unverified_models import UNVERIFIED_MODELS_EXCLUDING_BEDROCK


def __getattr__(name: str) -> Any:
    if name == "LLMStreamChunk":
        from nexus.sdk.llm import streaming

        return getattr(streaming, name)
    if name == "UNVERIFIED_MODELS_EXCLUDING_BEDROCK":
        from nexus.sdk.llm.utils import unverified_models

        return getattr(unverified_models, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    # Auth
    "CredentialStore",
    "OAuthCredentials",
    "OpenAISubscriptionAuth",
    "OPENAI_CODEX_MODELS",
    # Core
    "CLEANUP_PROFILE_NAME",
    # Decision models
    "Choice",
    "ChoiceAnswer",
    "DecisionJSON",
    "DecisionModel",
    "DecisionReply",
    "DecisionResult",
    "DecisionUsage",
    "Noul",
    "NoulAnswer",
    "NoulCriteria",
    "Question",
    "Score",
    "ScoreAnswer",
    "aclean_outward_text",
    "clean_outward_text",
    "FallbackStrategy",
    "LLMResponse",
    "LLM",
    "LLMCallContext",
    "LLM_PROFILE_SCHEMA_VERSION",
    "LLMRegistry",
    "LLMSession",
    "LLMProfileLoader",
    "LLMProfileMutator",
    "LLMProfileStore",
    "MetaProfile",
    "MetaProfileClass",
    "MetaProfileLimitExceeded",
    "MetaProfileStore",
    "ModelRouteInfo",
    "ModelRouterSelection",
    "ModelRouterStatus",
    "ModelRouterUpdateRequest",
    "RouterLLM",
    "RegistryEvent",
    # Messages
    "Message",
    "MessageToolCall",
    "TextContent",
    "ImageContent",
    "ThinkingBlock",
    "RedactedThinkingBlock",
    "ReasoningItemModel",
    "content_to_str",
    # Streaming
    "AsyncTokenCallbackType",
    "LLMStreamChunk",
    "TokenCallbackType",
    # Metrics
    "Metrics",
    "MetricsSnapshot",
    "TokenUsage",
    # Runtime metadata
    "ModelRuntimeMetadata",
    # Models
    "VERIFIED_MODELS",
    "UNVERIFIED_MODELS_EXCLUDING_BEDROCK",
    "get_unverified_models",
]
