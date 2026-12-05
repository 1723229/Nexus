"""This server's side of the launch pipeline in :mod:`nexus.sdk.launch`.

Resolves a start request's agent source with this server's stores, describes
this process as a ``LaunchRuntime``, and serializes a resolved source for a
conversation container to finalize.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from pydantic import TypeAdapter

from nexus.agent_server.config import ACPSkillSourcing, Config
from nexus.agent_server.persistence import PersistedSettings, ServerStores
from nexus.agent_server.skills_service import (
    discover_profile_skills,
)
from nexus.sdk.agent import ACPAgent
from nexus.sdk.agent.base import AgentBase
from nexus.sdk.conversation.request import StartConversationRequest
from nexus.sdk.errors import (
    Busy,
    DomainError,
    NotFound,
    OperationFailed,
    Unprocessable,
)
from nexus.sdk.launch import (
    AgentLaunchError,
    LaunchRuntime,
    LaunchSource,
    LaunchStoreError,
    LaunchStores,
    ResolvedLaunch,
    resolve,
)
from nexus.sdk.profiles.resolver import ProfileNotFound
from nexus.sdk.secret import SecretSource
from nexus.sdk.settings.model import (
    ACPAgentSettings,
    validate_agent_settings,
)
from nexus.sdk.tool import BROWSER_TOOL_NAME, is_tool_usable
from nexus.sdk.utils.cipher import Cipher
from nexus.sdk.utils.pydantic_secrets import (
    SecretContext,
    cipher_context,
    client_context,
)


_SECRETS_ADAPTER: TypeAdapter[dict[str, SecretSource]] = TypeAdapter(
    dict[str, SecretSource]
)


def server_launch_stores(
    settings: PersistedSettings, stores: ServerStores, cipher: Cipher | None
) -> LaunchStores:
    llm_store = stores.llm_profiles
    verification = getattr(settings.agent_settings, "verification", None)
    return LaunchStores(
        llm_profiles=llm_store,
        llm_profile_names=lambda: [n.removesuffix(".json") for n in llm_store.list()],
        mcp_config=settings.agent_settings.mcp_config,
        skills=discover_profile_skills,
        critic_api_key=verification.critic_api_key if verification else None,
        agent_profiles=stores.agent_profiles,
        meta_profiles=stores.meta_profiles,
        cipher=cipher,
    )


def live_launch_runtime(
    acp_skill_sourcing: ACPSkillSourcing, *, enable_browser: bool
) -> LaunchRuntime:
    return LaunchRuntime(
        browser_available=enable_browser and is_tool_usable(BROWSER_TOOL_NAME),
        acp_skill_sourcing=acp_skill_sourcing,
    )


def target_launch_runtime(config: Config) -> LaunchRuntime:
    """Describe the runtime this server's launches run in, without starting it."""
    return live_launch_runtime(
        config.acp_skill_sourcing, enable_browser=config.enable_browser
    )


def configured_browser_available(config: Config) -> bool | None:
    """Browser availability fixed by ``config``; ``None`` means probe this process."""
    return None if config.enable_browser else False


def launch_source(
    request: StartConversationRequest,
    stores: Callable[[], LaunchStores],
    cipher: Cipher | None,
) -> LaunchSource:
    """Turn the request's agent source into a launch source (blocking)."""
    context = _decryption_context(request, cipher)
    additions = request.agent_launch_additions
    llm_profile_ref = additions.llm_profile_ref if additions else None
    if request.agent_profile_id is not None:
        return resolve(
            request.agent_profile_id, stores(), llm_profile_ref=llm_profile_ref
        )
    agent: AgentBase | None = request.agent
    if agent is not None:
        if context is None:
            return agent
        return type(agent).model_validate(
            agent.model_dump(mode="json", context=client_context("plaintext")),
            context=context,
        )
    if request.agent_settings is None:
        raise AgentLaunchError("The start request has no agent source")
    try:
        settings = validate_agent_settings(request.agent_settings, context=context)
    except (TypeError, ValueError) as exc:
        raise AgentLaunchError(f"Invalid agent_settings: {exc}") from exc
    return ResolvedLaunch(settings=settings)


def request_secrets(
    request: StartConversationRequest, cipher: Cipher | None
) -> dict[str, SecretSource]:
    """The request's secrets, decrypted when the client encrypted them."""
    context = _decryption_context(request, cipher)
    if context is None:
        return dict(request.secrets)
    return _SECRETS_ADAPTER.validate_python(
        _SECRETS_ADAPTER.dump_python(
            request.secrets, mode="json", context=client_context("plaintext")
        ),
        context=context,
    )


def _decryption_context(
    request: StartConversationRequest, cipher: Cipher | None
) -> SecretContext | None:
    if not request.secrets_encrypted:
        return None
    if cipher is None:
        raise ValueError(
            "Cannot decrypt secrets: cipher not configured. "
            "Set NEXUS_SECRET_KEY environment variable."
        )
    return cipher_context(cipher)


LaunchFailure = ProfileNotFound | AgentLaunchError | LaunchStoreError


def launch_error(exc: LaunchFailure) -> DomainError:
    """The domain error a route raises for a failed launch."""
    if isinstance(exc, ProfileNotFound):
        return NotFound(str(exc))
    if isinstance(exc, AgentLaunchError):
        return Unprocessable(exc.to_detail())
    if exc.retryable:
        return Busy(str(exc))
    return OperationFailed(str(exc))


def scoped_secrets(
    secrets: Mapping[str, SecretSource], source: LaunchSource
) -> dict[str, SecretSource]:
    """Drop the request secrets a profile's ``secret_refs`` does not allow."""
    allowed = source.allowed_secrets if isinstance(source, ResolvedLaunch) else None
    if allowed is None:
        return dict(secrets)
    return {name: value for name, value in secrets.items() if name in allowed}


def is_codex_source(source: LaunchSource) -> bool:
    if isinstance(source, ResolvedLaunch):
        settings = source.settings
        return isinstance(settings, ACPAgentSettings) and settings.acp_server == "codex"
    return isinstance(source, ACPAgent) and source.acp_server == "codex"
