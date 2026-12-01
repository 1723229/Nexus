"""One ACP agent session: start it, restore it, configure it, prompt it, cancel it, end it.

The agent runs wherever the ExecutionRuntime puts it; this module only speaks ACP over the two streams the runtime hands
back.  Adapted from OpenHands software-agent-sdk (MIT), openhands-sdk/openhands/sdk/agent/acp_agent.py.  Changed:
restore is negotiated from what the agent advertised (session/resume or session/load) and never falls back to a new
session, because that would silently drop the conversation; the model and the reasoning effort are found by config
option category and set through set_config_option.

Not done here, on purpose: authenticate is not called (dsh advertises no auth methods), and session/close is not sent
(ending the process is enough, and whether an agent keeps a closed session resumable is unverified).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import acp
from acp.core import ClientSideConnection
from acp.schema import ClientCapabilities, Implementation, TextContentBlock

from .bridge_client import KEEPALIVE_SECONDS, BridgeClient, Handlers
from .contracts import LOAD, RESUME, AgentFeatures, OptionValue, ProviderCapabilities, SessionOptions, describe, read_features
from .idle import ActivityClock, IdleTimeoutError, wait_until_idle
from .mcp_servers import McpServerSpec, SkippedServer, to_acp_servers
from .runtime import AcpTransport, ExecutionRuntime

STARTUP_TIMEOUT_SECONDS = 180.0
CANCEL_DRAIN_SECONDS = 2.0
CLIENT_INFO = Implementation(name="platform", title="Platform ACP client", version="1.0.0")


class SessionRestoreError(RuntimeError):
    """The agent could not reopen the session it was asked to continue."""


class OptionError(ValueError):
    """A model or effort choice the session does not offer."""


def _seen(task: asyncio.Future[Any]) -> None:
    """Mark a task's outcome as seen, so an error nobody awaits any more is not reported as unretrieved."""
    if not task.cancelled():
        task.exception()


async def _shutdown(conn: ClientSideConnection, transport: AcpTransport) -> None:
    with contextlib.suppress(Exception):
        await conn.close()
    await transport.close()


async def _start(
    conn: ClientSideConnection,
    client: BridgeClient,
    features: AgentFeatures,
    cwd: Path,
    servers: list[Any],
    restore_id: str | None,
) -> tuple[Any, str]:
    """Create the session, or reopen restore_id; the agent's response and the session id."""
    if restore_id is None:
        response = await conn.new_session(cwd=str(cwd), mcp_servers=servers)
        return response, response.session_id
    try:
        if features.restore == RESUME:
            return await conn.resume_session(session_id=restore_id, cwd=str(cwd), mcp_servers=servers), restore_id
        if features.restore == LOAD:
            client.muted = True  # load replays the whole conversation as updates, and it is stored already
            try:
                return await conn.load_session(cwd=str(cwd), session_id=restore_id, mcp_servers=servers), restore_id
            finally:
                client.muted = False
    except Exception as error:
        raise SessionRestoreError(f"the agent could not restore session {restore_id}") from error
    raise SessionRestoreError("the agent offers neither session/resume nor session/load")


class AcpSession:
    """A live ACP session on a running agent.  Build one with open and end it with close."""

    def __init__(
        self,
        conn: ClientSideConnection,
        transport: AcpTransport,
        clock: ActivityClock,
        session_id: str,
        capabilities: ProviderCapabilities,
        skipped: Sequence[SkippedServer],
        restored: bool,
    ) -> None:
        self._conn = conn
        self._transport = transport
        self._clock = clock
        self._prompt: asyncio.Future[Any] | None = None
        self._closed = False
        self.session_id = session_id
        self.capabilities = capabilities
        self.skipped_servers = tuple(skipped)
        self.restored = restored
        self.needs_restart = False

    @classmethod
    async def open(
        cls,
        runtime: ExecutionRuntime,
        argv: Sequence[str],
        env: Mapping[str, str],
        cwd: Path,
        handlers: Handlers,
        *,
        mcp_servers: Sequence[McpServerSpec] = (),
        restore_id: str | None = None,
        known_options: SessionOptions | None = None,
        startup_timeout: float = STARTUP_TIMEOUT_SECONDS,
        keepalive: float = KEEPALIVE_SECONDS,
    ) -> AcpSession:
        """Launch the agent and open a session on it.

        With restore_id the agent reopens that session; when it cannot, SessionRestoreError is raised and no new session
        is started.  known_options stand in for the model and effort options when a restore response carries none.
        The agent is ended again when anything here fails.  keepalive is how often a permission request that waits for a
        person tells the idle watchdog that someone is still deciding.
        """
        clock = ActivityClock()
        client = BridgeClient(clock, handlers, keepalive=keepalive)
        transport = await runtime.launch(argv, env, cwd)
        # BridgeClient implements only the callbacks an agent makes here; the SDK's Client protocol also lists the
        # file system and terminal methods this client does not advertise.
        conn = ClientSideConnection(cast(Any, client), transport.writer, transport.reader, use_unstable_protocol=True)
        try:
            init = await asyncio.wait_for(
                conn.initialize(
                    protocol_version=acp.PROTOCOL_VERSION, client_capabilities=ClientCapabilities(), client_info=CLIENT_INFO
                ),
                startup_timeout,
            )
            features = read_features(init)
            servers, skipped = to_acp_servers(mcp_servers, features)
            response, session_id = await asyncio.wait_for(
                _start(conn, client, features, cwd, list(servers), restore_id), startup_timeout
            )
            capabilities = describe(init, response)
            if restore_id is not None and known_options is not None and capabilities.options == SessionOptions():
                capabilities = dataclasses.replace(capabilities, options=known_options)
        except BaseException:
            await _shutdown(conn, transport)
            raise
        return cls(conn, transport, clock, session_id, capabilities, skipped, restore_id is not None)

    @property
    def features(self) -> AgentFeatures:
        return self.capabilities.features

    @property
    def alive(self) -> bool:
        return self._transport.returncode is None

    @property
    def reusable(self) -> bool:
        """Whether the next turn can use this session as it is: the agent runs and no cancelled prompt is left unfinished."""
        return self.alive and not self.needs_restart

    @property
    def stderr_tail(self) -> str:
        return self._transport.stderr_tail()

    async def set_model(self, value: str) -> None:
        options = self.capabilities.options
        await self._set_option(options.model_option_id, options.models, value, "model")
        self._choose(current_model=value)

    async def set_effort(self, value: str) -> None:
        """Set the reasoning effort; the empty string is the agent's own default where it offers one."""
        options = self.capabilities.options
        await self._set_option(options.effort_option_id, options.efforts, value, "reasoning effort")
        self._choose(current_effort=value)

    async def prompt(self, text: str, *, idle_limit: float) -> str:
        """Run one prompt and return its stop reason.

        Any update from the agent counts as progress; IdleTimeoutError is raised after idle_limit seconds without one, once
        the prompt has been cancelled.  Other failures are the agent's own and are raised as they come.
        """
        if self._prompt is not None and not self._prompt.done():
            raise RuntimeError("a prompt is already running on this session")
        self._clock.touch()
        task = asyncio.ensure_future(self._conn.prompt(session_id=self.session_id, prompt=[TextContentBlock(text=text)]))
        task.add_done_callback(_seen)
        self._prompt = task
        try:
            response = await wait_until_idle(task, self._clock, idle_limit)
        except IdleTimeoutError:
            await self.cancel()
            raise
        except BaseException:
            task.cancel()
            raise
        finally:
            if self._prompt is task:
                self._prompt = None
        return str(response.stop_reason)

    async def cancel(self, grace: float = CANCEL_DRAIN_SECONDS) -> bool:
        """Ask the agent to stop the running prompt and wait up to grace seconds for it to end.

        True when nothing is running or the prompt ended in time.  False marks the session as needing a restart: the
        agent kept going, so the next turn must not reuse this process.
        """
        task = self._prompt
        if task is None or task.done():
            return True
        await self._conn.cancel(session_id=self.session_id)
        done, _ = await asyncio.wait({task}, timeout=grace)
        if not done:
            self.needs_restart = True
        return bool(done)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        await _shutdown(self._conn, self._transport)

    async def _set_option(self, option_id: str | None, values: tuple[OptionValue, ...], value: str, label: str) -> None:
        if option_id is None:
            raise OptionError(f"the agent offers no {label} option")
        if value not in {item.value for item in values}:
            raise OptionError(f"{value!r} is not one of the {label} values the agent offers")
        await self._conn.set_config_option(option_id, self.session_id, value)

    def _choose(self, *, current_model: str | None = None, current_effort: str | None = None) -> None:
        """Record a choice the agent accepted.  An empty effort is a real value, so only None means unchanged."""
        options = self.capabilities.options
        if current_model is not None:
            options = dataclasses.replace(options, current_model=current_model)
        if current_effort is not None:
            options = dataclasses.replace(options, current_effort=current_effort)
        self.capabilities = dataclasses.replace(self.capabilities, options=options)
