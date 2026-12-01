"""The actor of a turn: claims it, runs its agent from start to end, and ends it.

One agent process serves one turn.  It is started for the turn, resumes the conversation's session when there is one and
is ended with the turn, so a turn never depends on which worker ran the one before it.  Keeping the process alive between
turns is an optimization left for later; nothing here stands in its way.

While the agent works the turn is supervised: the lease is kept up, a cancel request cancels the agent, and a lost lease
stops everything without another write.  Every other way a turn can go wrong ends it through ending.end_turn, as a failure
with a code and a message that holds no secret.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...infrastructure.acp import errors
from ...infrastructure.acp.contracts import resolve_option
from ...infrastructure.acp.local import LocalRuntime
from ...infrastructure.acp.normalizer import TurnEnd
from ...infrastructure.acp.providers import ProviderRegistry, default_registry
from ...infrastructure.acp.runtime import ExecutionRuntime
from ...infrastructure.acp.security import SecretMasker
from ...infrastructure.acp.session import AcpSession, SessionRestoreError
from ...infrastructure.acp.skills import render_prompt_suffix, write_skill_files
from ...infrastructure.config.settings import get_settings
from ...infrastructure.object_storage import ObjectStorage, get_object_storage
from ..conversation.models import Conversation
from . import turns
from .attachments import AttachmentError, materialize
from .ending import end_turn
from .handlers import TurnHandlers
from .journal import JournalWriter, SessionFactory
from .launch import Launch, LaunchError, load_launch
from .models import SessionTurn
from .permissions import PermissionGate
from .prompt import PromptData, compose_prompt, prompt_data
from .recorder import Sink, TurnRecorder
from .supervisor import TurnSupervisor
from .turns import TurnStatus

logger = logging.getLogger(__name__)

SKILLS_DIR = Path(".platform") / "skills"


class LeaseLost(Exception):
    """Another process owns the turn now; nothing more may be written for it."""


@dataclass(frozen=True, slots=True)
class Outcome:
    status: TurnStatus
    error_code: str | None = None
    error_message: str | None = None
    stop_reason: str | None = None
    installed_suffix: bool = False


_CANCELLED = Outcome(TurnStatus.CANCELLED, "cancelled", None, "cancelled")


def _failed(code: str, message: str) -> Outcome:
    return Outcome(TurnStatus.FAILED, code, message)


def _outcome_of(stop: str, suffix_due: bool) -> Outcome:
    if stop == "cancelled":
        return _CANCELLED
    if stop == "refusal":
        return Outcome(TurnStatus.FAILED, errors.USAGE_POLICY, "The agent refused the request", stop)
    return Outcome(TurnStatus.SUCCEEDED, stop_reason=stop, installed_suffix=suffix_due)


@dataclass(slots=True)
class _Run:
    """Everything one run of a turn shares between its steps."""

    turn: SessionTurn
    launch: Launch
    recorder: TurnRecorder
    handlers: TurnHandlers
    supervisor: TurnSupervisor
    masker: SecretMasker
    session: AcpSession | None = None


class SessionActor:
    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        registry: ProviderRegistry | None = None,
        runtime: ExecutionRuntime | None = None,
        storage: ObjectStorage | None = None,
        workspace_root: Path | None = None,
        owner: str | None = None,
        sink: Sink | None = None,
        sink_for: Callable[[int], Sink] | None = None,
        auto_approve: bool | None = None,
        idle_limit: float | None = None,
        retry_delays: Sequence[float] = errors.RETRY_DELAYS,
        poll: float = 1.0,
        supervisor_poll: float | None = None,
    ) -> None:
        settings = get_settings()
        self._factory = session_factory
        self._writer = JournalWriter(session_factory)
        self._registry = registry or default_registry()
        self._runtime = runtime or LocalRuntime()
        self._storage = storage or get_object_storage()
        self._workspace_root = workspace_root or Path(settings.RUNNER_WORKSPACE_ROOT)
        self._owner = owner or f"actor-{os.getpid()}-{uuid4().hex[:8]}"
        self._sink = sink
        self._sink_for = sink_for
        self._auto_approve = settings.ACP_AUTO_APPROVE if auto_approve is None else auto_approve
        self._idle_limit = float(settings.ACP_IDLE_TIMEOUT_SECONDS) if idle_limit is None else idle_limit
        self._retry_delays = tuple(retry_delays)
        self._poll = poll
        self._supervisor_poll = poll if supervisor_poll is None else supervisor_poll

    async def run(self, turn_id: int) -> None:
        """Run one turn to its end; nothing happens when another worker already took it."""
        async with self._factory() as db:
            turn = await turns.claim(db, turn_id, self._owner)
            await db.commit()
        if turn is None:
            return
        try:
            async with self._factory() as db:
                launch = await load_launch(db, turn, self._registry, self._workspace_root)
        except LaunchError as error:
            await self._finish(turn, _failed(error.code, str(error)), "")
            return
        masker = SecretMasker(launch.env.secrets)
        sink = self._sink_for(turn.conversation_id) if self._sink_for is not None else self._sink
        recorder = TurnRecorder(self._writer, turn.conversation_id, turn.id, masker, sink)
        gate = PermissionGate(
            recorder,
            self._factory,
            turn.conversation_id,
            turn.id,
            self._owner,
            auto_approve=self._auto_approve,
            poll=self._poll,
        )
        supervisor = TurnSupervisor(self._factory, turn.id, self._owner, poll=self._supervisor_poll)
        state = _Run(turn, launch, recorder, TurnHandlers(recorder, gate), supervisor, masker)
        try:
            async with supervisor:
                await recorder.note(
                    "turn_started",
                    {"provider": turn.provider, "attempt": turn.attempt, "input_message_id": turn.input_message_id},
                    key="turn_started",
                )
                outcome = await self._execute(state)
        except LeaseLost:
            logger.warning("turn %s was taken over by another worker; it is left to them", turn.id)
            return
        except Exception:
            logger.exception("turn %s failed unexpectedly", turn.id)
            outcome = _failed("internal_error", "The turn failed unexpectedly")
        finally:
            if state.session is not None:
                await state.session.close()
        end: TurnEnd = (
            "completed"
            if outcome.status == TurnStatus.SUCCEEDED
            else "cancelled"
            if outcome.status == TurnStatus.CANCELLED
            else "failed"
        )
        await recorder.end(end)
        await self._finish(turn, outcome, recorder.answer_text)

    async def _finish(self, turn: SessionTurn, outcome: Outcome, text: str) -> None:
        async with self._factory() as db:
            ended = await end_turn(
                db,
                turn,
                self._owner,
                outcome.status,
                text=text,
                error_code=outcome.error_code,
                error_message=outcome.error_message,
                stop_reason=outcome.stop_reason,
            )
            if ended is not None:
                conversation = await db.get(Conversation, turn.conversation_id)
                if conversation is not None:
                    conversation.session_status = "idle"
                    if outcome.installed_suffix:
                        conversation.suffix_installed = True
            await db.commit()

    async def _execute(self, state: _Run) -> Outcome:
        launch, recorder = state.launch, state.recorder
        conversation = launch.conversation
        try:
            async with self._factory() as db:
                files = await materialize(db, self._storage, launch.workspace, conversation, launch.message)
        except AttachmentError as error:
            return _failed("attachment_error", str(error))
        if files:
            await recorder.note("files_materialized", {"files": [file.as_event() for file in files]}, key="files")
        data = prompt_data(launch.message)
        same_place = conversation.session_cwd == str(launch.workspace.path)
        restore_id = conversation.provider_session_id if same_place else None
        fresh = restore_id is None
        suffix_due = fresh or not conversation.suffix_installed
        suffix = self._suffix(launch) if suffix_due else ""
        try:
            session = await self._open(state, restore_id)
        except Exception as error:
            return await self._open_failed(state, error)
        state.session = session
        await self._remember(state, session, fresh)
        await self._apply_options(state, session, data)
        if state.supervisor.cancel_requested.is_set():
            return _CANCELLED
        return await self._prompt_with_retries(state, compose_prompt(data, files=files, suffix=suffix), suffix_due)

    async def _open(self, state: _Run, restore_id: str | None) -> AcpSession:
        launch = state.launch
        return await AcpSession.open(
            self._runtime,
            launch.argv,
            launch.env.variables,
            launch.workspace.path,
            state.handlers,
            mcp_servers=launch.injection.mcp_servers,
            restore_id=restore_id,
        )

    async def _open_failed(self, state: _Run, error: Exception) -> Outcome:
        if isinstance(error, SessionRestoreError):
            cause = errors.error_detail(error.__cause__ or error, state.masker)
            code, detail = "session_restore_failed", f"{error}: {cause}"
        else:
            code, detail = errors.classify_init_error(error), errors.error_detail(error, state.masker)
        await state.recorder.note("session_error", {"code": code, "message": detail}, key="session_error")
        return _failed(code, detail)

    def _suffix(self, launch: Launch) -> str:
        """The catalog of the skills, as files in the workspace, and the names of the secrets the agent has."""
        docs = launch.injection.docs
        locations = write_skill_files(launch.workspace.path / SKILLS_DIR, docs) if docs else {}
        secrets = set(launch.env.secrets)
        names = [name for name, value in launch.env.variables.items() if value in secrets]
        return render_prompt_suffix(docs, locations, names)

    async def _remember(self, state: _Run, session: AcpSession, fresh: bool) -> None:
        launch = state.launch
        async with self._factory() as db:
            conversation = await db.get(Conversation, launch.conversation.id)
            if conversation is not None:
                conversation.provider_session_id = session.session_id
                conversation.session_cwd = str(launch.workspace.path)
                conversation.session_status = "running"
                conversation.provider_capabilities_json = json.dumps(session.capabilities.as_dict())
                if fresh:
                    conversation.injected_fingerprint = launch.injection.fingerprint
                    conversation.suffix_installed = False
            await db.commit()
        if not fresh:
            return
        injection = launch.injection
        if injection.skills:
            skills = [{"id": s.skill_id, "version": s.version, "name": s.doc.name} for s in injection.skills]
            await state.recorder.note("skills_loaded", {"skills": skills}, key="skills_loaded")
        left_out = [{"name": item.name, "reason": item.reason} for item in (*session.skipped_servers, *injection.unreadable)]
        if left_out:
            await state.recorder.note("mcp_skipped", {"servers": left_out}, key="mcp_skipped")

    async def _apply_options(self, state: _Run, session: AcpSession, data: PromptData) -> None:
        """Choose the model and the reasoning effort the turn asks for; one the agent refuses is recorded, not fatal."""
        turn, conversation = state.turn, state.launch.conversation
        model = turn.model or conversation.selected_model
        effort = turn.reasoning_effort
        if effort is None:
            effort = data.effort if data.effort is not None else conversation.selected_reasoning_effort
        options = session.capabilities.options
        choices = (
            ("model", model, options.models, options.current_model, session.set_model),
            ("reasoning_effort", effort, options.efforts, options.current_effort, session.set_effort),
        )
        for label, chosen, offered, current, apply in choices:
            if chosen is None:
                continue
            wanted = resolve_option(chosen, offered)  # the client names a model by its label
            if wanted == current:
                continue
            try:
                await apply(wanted)
            except Exception as error:
                reason = errors.error_detail(error, state.masker)
                await state.recorder.note(
                    "config_rejected", {"option": label, "value": wanted, "reason": reason}, key=f"config:{label}"
                )

    async def _prompt_with_retries(self, state: _Run, text: str, suffix_due: bool) -> Outcome:
        delays = iter(self._retry_delays)
        while True:
            session = state.session
            if session is None:
                return _failed("internal_error", "The agent session is gone")
            try:
                stop = await self._prompt(session, text, state.supervisor)
            except LeaseLost:
                raise
            except Exception as error:
                outcome = await self._after_error(state, error, next(delays, None))
                if outcome is not None:
                    return outcome
                continue
            if stop != "cancelled" and await state.supervisor.cancel_flagged():
                return _CANCELLED
            return _outcome_of(stop, suffix_due)

    async def _after_error(self, state: _Run, error: Exception, delay: float | None) -> Outcome | None:
        """The outcome a failed prompt ends the turn with, or None when it is to be tried again."""
        recorder = state.recorder
        code = errors.classify_turn_error(error)
        detail = errors.error_detail(error, state.masker)
        if delay is None or not errors.is_retriable(error) or state.supervisor.cancel_requested.is_set():
            await recorder.note("session_error", {"code": code, "message": detail}, key="session_error")
            return _failed(code, detail)
        key = f"retry:{recorder.normalizer.attempt}"
        await recorder.note("turn_retry", {"code": code, "message": detail, "delay": delay}, key=key)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(state.supervisor.cancel_requested.wait(), delay)
        if state.supervisor.cancel_requested.is_set():
            return _CANCELLED
        await recorder.new_attempt()
        session = state.session
        if session is not None and not session.reusable:
            await session.close()
            try:
                state.session = await self._open(state, session.session_id)
            except Exception as reopen_error:
                return await self._open_failed(state, reopen_error)
        return None

    async def _prompt(self, session: AcpSession, text: str, supervisor: TurnSupervisor) -> str:
        """Run one prompt; a cancel request cancels the agent, a lost lease abandons it."""
        task = asyncio.ensure_future(session.prompt(text, idle_limit=self._idle_limit))
        cancel = asyncio.ensure_future(supervisor.cancel_requested.wait())
        lost = asyncio.ensure_future(supervisor.lease_lost.wait())
        watched: set[asyncio.Future[Any]] = {task, cancel, lost}
        try:
            await asyncio.sleep(0)  # lets the prompt start, so that a cancel finds it running
            done, _ = await asyncio.wait(watched, return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                return await task
            if lost in done:
                raise LeaseLost
            if not await session.cancel():
                task.cancel()  # the agent ignored the cancel; the process is ended with the turn
            await asyncio.gather(task, return_exceptions=True)
            return "cancelled"
        finally:
            for future in watched:
                future.cancel()
            await asyncio.gather(*watched, return_exceptions=True)
