"""Installed model adapters. The management API and runtime use the same registry."""

from collections.abc import Callable
from dataclasses import dataclass

from nexus.sdk.settings.acp_install_catalog import ACP_INSTALL_CATALOG

from .resolver import Credential, _claude, _codex


@dataclass(frozen=True)
class Adapter:
    id: str
    name: str
    protocol: str
    build: Callable[[Credential], dict[str, str]]
    cli_package: str = ""
    cli_version_field: str = "version"
    executable: str | None = None
    adapter_package: str | None = None

    def install_spec(self) -> tuple[str, str, str, str]:
        spec = ACP_INSTALL_CATALOG.get(self.id)
        executable = self.executable or (spec.binary_name if spec else self.id)
        package = self.adapter_package or (spec.packages[0].name if spec else "")
        return executable, package, self.cli_package, self.cli_version_field


ADAPTERS: dict[str, Adapter] = {}


def register(adapter: Adapter) -> None:
    if adapter.id in ADAPTERS:
        raise ValueError(f"Duplicate model adapter {adapter.id}")
    ADAPTERS[adapter.id] = adapter


register(
    Adapter("claude-code", "Claude Code", "anthropic-messages", _claude, "@anthropic-ai/claude-agent-sdk", "claudeCodeVersion")
)
register(Adapter("codex", "Codex", "openai-responses", _codex, "@openai/codex"))
