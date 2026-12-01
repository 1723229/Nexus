"""The ACP providers a deployment can run: key, display name and launch command, with the package version pinned.

Adapted from OpenHands software-agent-sdk (MIT), openhands-sdk/openhands/sdk/settings/acp_providers.py and
acp_install_catalog.py.  Kept: one record per provider, and a default launch command that names an exact package
version (``npx -y --prefer-offline <package>@<version>``), so a start never pulls whatever is newest.  Left out: session
modes, credential files, data-directory isolation and conflicting environment variables have no caller here, and what an
agent can do (session restore, model and effort options, MCP transports) is read from the agent itself at initialize,
see contracts.py.

``dsh``, the platform provider, is the default and the only one enabled unless ``ACP_ENABLED_PROVIDERS`` says otherwise.
"""

from __future__ import annotations

import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..config.settings import get_settings

PLATFORM_PROVIDER = "dsh"
DSH_PATCH = Path(__file__).with_name("dsh_platform.patch.yml")


@dataclass(frozen=True, slots=True)
class Package:
    """An npm package at an exact version."""

    name: str
    version: str

    def npx(self, *args: str) -> tuple[str, ...]:
        return ("npx", "-y", "--prefer-offline", f"{self.name}@{self.version}", *args)


# dsh: initialize, new and resumed sessions and real prompts have been run against exactly this version.
DSH = Package("@deepseek-ai/dsh", "0.2.3-alpha.3")
# codex and claude-code: the versions npx had cached on the development machine, which has only run codex-acp with
# --help.  Neither has been through a session here; verify with a real handshake before enabling one.
CODEX = Package("@agentclientprotocol/codex-acp", "2.12.1")
CLAUDE = Package("@agentclientprotocol/claude-agent-acp", "0.113.0")

DISPLAY_NAMES = {"codex": "Codex", "claude-code": "Claude Code", PLATFORM_PROVIDER: "DSH"}


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    key: str
    display_name: str
    command: tuple[str, ...]
    enabled: bool = True


def _default_command(key: str, platform_model: bool) -> tuple[str, ...]:
    if key == "codex":
        return CODEX.npx()
    if key == "claude-code":
        return CLAUDE.npx()
    # dsh: its native ACP profile, routed to the platform's OpenAI-compatible model when one is configured.
    patch = ("--patch", str(DSH_PATCH)) if platform_model else ()
    return DSH.npx("--profile", "acp", *patch)


def build_providers(enabled: str, commands: Mapping[str, str], *, platform_model: bool) -> tuple[ProviderSpec, ...]:
    """Every built-in provider, marked enabled or not.

    ``enabled`` is the comma-separated allow-list; empty means only the platform provider.  ``commands`` holds a
    configured launch command per provider key, where an empty one means the pinned default.  ``platform_model`` says
    whether the platform's own model is configured, which dsh needs its patch file for.
    """
    allowed = {item.strip() for item in enabled.split(",") if item.strip()} or {PLATFORM_PROVIDER}
    unknown = sorted(allowed - set(DISPLAY_NAMES))
    if unknown:
        raise ValueError(
            f"Unknown ACP provider in ACP_ENABLED_PROVIDERS: {', '.join(unknown)} (known: {', '.join(DISPLAY_NAMES)})"
        )
    specs: list[ProviderSpec] = []
    for key, display_name in DISPLAY_NAMES.items():
        configured = tuple(shlex.split(commands.get(key, "")))
        command = configured or _default_command(key, platform_model)
        specs.append(ProviderSpec(key, display_name, command, key in allowed))
    return tuple(specs)


class ProviderRegistry:
    """The providers of one deployment; only enabled ones can be used."""

    def __init__(self, specs: Sequence[ProviderSpec]) -> None:
        self._specs: dict[str, ProviderSpec] = {}
        for spec in specs:
            if spec.key in self._specs:
                raise ValueError(f"Duplicate ACP provider: {spec.key}")
            if not spec.command:
                raise ValueError(f"ACP provider {spec.key} has no command")
            self._specs[spec.key] = spec

    def get(self, key: str) -> ProviderSpec:
        try:
            spec = self._specs[key]
        except KeyError as error:
            raise KeyError(f"Unknown ACP provider: {key}") from error
        if not spec.enabled:
            raise KeyError(f"ACP provider is disabled: {key}")
        return spec

    def enabled(self) -> tuple[ProviderSpec, ...]:
        return tuple(spec for spec in self._specs.values() if spec.enabled)


def default_registry() -> ProviderRegistry:
    """The registry the deployment's settings describe."""
    settings = get_settings()
    commands = {
        "codex": settings.ACP_CODEX_COMMAND,
        "claude-code": settings.ACP_CLAUDE_COMMAND,
        PLATFORM_PROVIDER: settings.ACP_DSH_COMMAND,
    }
    platform_model = bool(settings.LLM_BASE_URL and settings.LLM_MODEL)
    return ProviderRegistry(build_providers(settings.ACP_ENABLED_PROVIDERS, commands, platform_model=platform_model))
