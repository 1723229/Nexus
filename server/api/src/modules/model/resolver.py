"""Which key and endpoint a conversation's adapter runs on: the caller's own, or the administrator's default.

A set is used whole. A personal key with no endpoint of its own runs against the vendor's address,
never the default's, or the caller's key would be sent to wherever the administrator pointed theirs.
The model follows the set too: the default's model name need not exist at the caller's endpoint.
"""

import json
from dataclasses import dataclass, field

CLAUDE_CODE = "claude-code"
CODEX = "codex"

PERSONAL = "personal"
DEFAULT = "default"


class NoCredentialError(Exception):
    """Neither a personal key nor a default one exists for the adapter."""


@dataclass(frozen=True)
class Credential:
    """One key, the endpoint it belongs to when it has one, and the model to ask for when it names one."""

    api_key: str = field(default="", repr=False)
    base_url: str | None = None
    model: str | None = None
    subscription: str = field(default="", repr=False)

    @property
    def has_subscription(self) -> bool:
        """Whether the account logs in with a subscription token or file instead of a key."""
        return bool(self.subscription.strip())

    @property
    def usable(self) -> bool:
        return bool(self.api_key.strip()) or self.has_subscription


@dataclass(frozen=True)
class Resolved:
    """What the engine is given: the secrets by name, the model, and which set they came from."""

    secrets: dict[str, str] = field(repr=False)
    model: str | None
    source: str


def _claude(chosen: Credential) -> dict[str, str]:
    """A subscription token goes alone: the engine strips a key and an endpoint beside it, so none is sent."""
    if chosen.has_subscription:
        return {"CLAUDE_CODE_OAUTH_TOKEN": chosen.subscription}

    secrets = {"ANTHROPIC_API_KEY": chosen.api_key}
    if chosen.base_url:
        secrets["ANTHROPIC_BASE_URL"] = chosen.base_url

    return secrets


def _codex(chosen: Credential) -> dict[str, str]:
    """Codex ignores OPENAI_BASE_URL and the model passed alone; both go through CODEX_CONFIG.

    A subscription login is sent alone, without a key or an endpoint, as for claude.
    """
    config: dict[str, object] = {}
    if chosen.has_subscription:
        secrets = {"CODEX_AUTH_JSON": chosen.subscription}
    else:
        secrets = {"OPENAI_API_KEY": chosen.api_key}
        if chosen.base_url:
            secrets["OPENAI_BASE_URL"] = chosen.base_url
            if chosen.base_url.rstrip("/") == "https://api.openai.com/v1":
                config["openai_base_url"] = chosen.base_url
            else:
                # A Responses-compatible gateway may lack OpenAI's remote
                # compaction protocol. Codex uses its normal model to summarize
                # history locally when the session uses a custom provider.
                config["model_provider"] = "nexus"
                config["model_providers"] = {
                    "nexus": {
                        "name": "Nexus",
                        "base_url": chosen.base_url,
                        "env_key": "OPENAI_API_KEY",
                        "wire_api": "responses",
                    }
                }
    if chosen.model:
        config["model"] = chosen.model
    if config:
        secrets["CODEX_CONFIG"] = json.dumps(config)

    return secrets


BUILDERS = {CLAUDE_CODE: _claude, CODEX: _codex}


def resolve(agent_kind: str, personal: Credential | None, default: Credential | None) -> Resolved:
    """The caller's own credential when it has a key, else the default; the whole set of one, never a mix.

    Raises:
        ValueError: The adapter is not one this deployment runs.
        NoCredentialError: Neither set has a key.
    """
    build = BUILDERS.get(agent_kind)
    if build is None:
        raise ValueError(f"Unknown agent kind: {agent_kind!r}.")

    if personal is not None and personal.usable:
        chosen, source = personal, PERSONAL
    elif default is not None and default.usable:
        chosen, source = default, DEFAULT
    else:
        raise NoCredentialError(agent_kind)

    return Resolved(secrets=build(chosen), model=chosen.model or None, source=source)
