"""What each provider offers before any conversation exists: its models and reasoning efforts, found by asking the agent.

The chat client needs the choices to draw its pickers on a page that has no session yet, and only the agent knows them
(its model list changes with its version and its credentials).  So a provider is probed: its process is started in a
scratch directory, a session is opened on it, the options of that session are read, and the process is ended.  A probe is
slow and starts a process, so the answer is kept for ``ttl`` seconds, a provider that is being probed is probed once however
many ask, and at most ``concurrency`` providers are probed at the same time.

A provider that cannot be probed has no answer (None), and the reason is logged.  That is not cached for as long as a
success, so a provider that was starting up is asked again soon, but a broken one is not started on every page load.
Inside a conversation the options that session was opened with are authoritative (``provider_capabilities_json``).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from ...infrastructure.acp.contracts import ProviderCapabilities
from ...infrastructure.acp.local import LocalRuntime
from ...infrastructure.acp.providers import ProviderRegistry, default_registry
from ...infrastructure.acp.runtime import ExecutionRuntime
from ...infrastructure.acp.session import AcpSession
from ...infrastructure.config.settings import get_settings
from .provider_env import platform_model_env

logger = logging.getLogger(__name__)

TTL_SECONDS = 300.0
FAILURE_TTL_SECONDS = 30.0
PROBE_TIMEOUT_SECONDS = 60.0
CONCURRENCY = 2


class _Silent:
    """Handlers of a probe: nobody is asking the agent anything, so nothing it asks is granted."""

    async def update(self, update: Any) -> None:
        return None

    async def permission(self, tool_call: Any, options: Sequence[Any]) -> str | None:
        return None

    async def elicitation(self, message: str, mode: Any) -> None:
        return None


class DiscoveryCache:
    def __init__(
        self,
        *,
        registry: ProviderRegistry | None = None,
        runtime: ExecutionRuntime | None = None,
        scratch_root: Path | None = None,
        ttl: float = TTL_SECONDS,
        failure_ttl: float = FAILURE_TTL_SECONDS,
        timeout: float = PROBE_TIMEOUT_SECONDS,
        concurrency: int = CONCURRENCY,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._registry = registry
        self._runtime = runtime or LocalRuntime()
        self._scratch_root = scratch_root
        self._ttl = ttl
        self._failure_ttl = failure_ttl
        self._timeout = timeout
        self._concurrency = concurrency
        self._clock = clock
        self._answers: dict[str, tuple[float, ProviderCapabilities | None]] = {}
        self._flying: dict[str, asyncio.Task[ProviderCapabilities | None]] = {}
        self._gate: asyncio.Semaphore | None = None
        self.probes = 0

    async def capabilities(self, provider: str) -> ProviderCapabilities | None:
        """What the provider offers, or None when it is not enabled or could not be probed."""
        found = self._answers.get(provider)
        if found is not None and found[0] > self._clock():
            return found[1]
        task = self._flying.get(provider)
        if task is None:
            task = asyncio.ensure_future(self._probe_once(provider))
            self._flying[provider] = task
            task.add_done_callback(lambda _: self._flying.pop(provider, None))
        # Shielded: a client that gives up waiting must not cancel the probe the others are waiting for.
        return await asyncio.shield(task)

    def forget(self) -> None:
        self._answers.clear()

    async def _probe_once(self, provider: str) -> ProviderCapabilities | None:
        if self._gate is None:
            self._gate = asyncio.Semaphore(self._concurrency)
        async with self._gate:
            result = await self._probe(provider)
        lifetime = self._ttl if result is not None else self._failure_ttl
        self._answers[provider] = (self._clock() + lifetime, result)
        return result

    async def _probe(self, provider: str) -> ProviderCapabilities | None:
        registry = self._registry or default_registry()
        try:
            spec = registry.get(provider)
        except KeyError:
            return None
        settings = get_settings()
        scratch = (self._scratch_root or Path(settings.RUNNER_WORKSPACE_ROOT).resolve()) / "_discovery" / provider
        scratch.mkdir(parents=True, exist_ok=True)
        self.probes += 1
        try:
            session = await asyncio.wait_for(
                AcpSession.open(
                    self._runtime,
                    spec.command,
                    platform_model_env(settings).variables,
                    scratch,
                    _Silent(),
                    startup_timeout=self._timeout,
                ),
                self._timeout + 5,
            )
        except Exception as error:
            logger.warning("provider %s could not be probed: %s: %s", provider, type(error).__name__, error)
            return None
        try:
            return session.capabilities
        finally:
            await session.close()


_default: DiscoveryCache | None = None


def default_discovery() -> DiscoveryCache:
    global _default
    if _default is None:
        _default = DiscoveryCache()
    return _default
