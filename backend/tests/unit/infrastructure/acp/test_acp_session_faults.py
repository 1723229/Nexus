"""AcpSession against the scripted agent when things go wrong: silence, errors, permissions, cancels and a crash."""

import asyncio
import contextlib
import json
import os
import time

import pytest
from acp.exceptions import RequestError
from acp.transports import default_environment

from src.infrastructure.acp.errors import (
    AUTH_REQUIRED,
    IDLE_TIMEOUT,
    PROMPT_ERROR,
    classify_turn_error,
    error_detail,
    is_retriable,
)
from src.infrastructure.acp.idle import IdleTimeoutError

IDLE = 30.0


async def eventually(check, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "the condition was not reached in time"
        await asyncio.sleep(0.02)


async def test_a_silent_agent_is_cancelled_after_the_idle_window_and_the_session_stays_usable(opener, new_recorder):
    recorder = new_recorder()
    session = await opener(recorder)

    with pytest.raises(IdleTimeoutError) as caught:
        await session.prompt("hang", idle_limit=1.0)

    assert classify_turn_error(caught.value) == IDLE_TIMEOUT
    assert is_retriable(caught.value) is False
    assert session.reusable
    assert await session.prompt("chunks back", idle_limit=IDLE) == "end_turn"
    assert recorder.said() == "back"


async def test_an_agent_that_keeps_sending_is_never_idle_however_long_the_turn_runs(opener, new_recorder):
    recorder = new_recorder()
    session = await opener(recorder, env={"MINIMAL_ACP_DELAY": "0.4"})

    started = time.monotonic()
    stop = await session.prompt("chunks a|b|c|d|e", idle_limit=1.0)

    assert stop == "end_turn"
    assert recorder.said() == "abcde"
    assert time.monotonic() - started > 1.0


@pytest.mark.parametrize(
    ("code", "retriable", "classified"),
    [(-32603, True, PROMPT_ERROR), (-32602, False, PROMPT_ERROR), (-32000, False, AUTH_REQUIRED)],
)
async def test_a_failed_prompt_is_classified_and_judged_for_retry_from_the_error_that_came_over_the_wire(
    opener, code, retriable, classified
):
    session = await opener()

    with pytest.raises(RequestError) as caught:
        await session.prompt(f"error {code}", idle_limit=IDLE)

    assert caught.value.code == code
    assert is_retriable(caught.value) is retriable
    assert classify_turn_error(caught.value) == classified
    assert error_detail(caught.value).startswith(f"[{code}]")
    assert session.reusable


async def test_an_error_that_clears_on_retry_leaves_the_same_session_working(opener, new_recorder):
    recorder = new_recorder()
    session = await opener(recorder)
    script = "error-once -32603\nchunks recovered"

    with pytest.raises(RequestError) as caught:
        await session.prompt(script, idle_limit=IDLE)
    assert is_retriable(caught.value)

    assert await session.prompt(script, idle_limit=IDLE) == "end_turn"
    assert recorder.said() == "recovered"


@pytest.mark.parametrize(
    ("choice", "said"),
    [("allow-once", "selected:allow-once"), ("reject-once", "selected:reject-once"), (None, "cancelled")],
)
async def test_what_is_decided_about_a_permission_request_is_what_the_agent_is_told(opener, new_recorder, choice, said):
    recorder = new_recorder(choice=choice)
    session = await opener(recorder)

    await session.prompt("permission call_9", idle_limit=IDLE)

    assert recorder.requests == [("call_9", ["allow-once", "reject-once"])]
    assert recorder.said() == said


async def test_a_person_taking_longer_than_the_idle_window_to_decide_does_not_time_the_turn_out(opener, new_recorder):
    recorder = new_recorder(choice="allow-once", delay=2.5)
    session = await opener(recorder, keepalive=0.2)

    stop = await session.prompt("permission call_1", idle_limit=1.0)

    assert stop == "end_turn"
    assert recorder.said() == "selected:allow-once"


async def test_cancelling_ends_a_running_prompt_as_cancelled_and_the_session_is_used_again(opener, new_recorder):
    recorder = new_recorder()
    session = await opener(recorder)
    running = asyncio.ensure_future(session.prompt("chunks start\nhang", idle_limit=IDLE))
    await eventually(lambda: recorder.thought() == "hanging")

    with pytest.raises(RuntimeError, match="already running"):
        await session.prompt("chunks never", idle_limit=IDLE)
    assert await session.cancel() is True

    assert await running == "cancelled"
    assert session.reusable
    assert await session.prompt("chunks again", idle_limit=IDLE) == "end_turn"
    assert recorder.said() == "startagain"


async def test_cancelling_with_nothing_running_is_a_plain_yes(opener):
    session = await opener()

    assert await session.cancel() is True
    assert session.reusable


async def test_an_agent_that_ignores_a_cancel_is_marked_for_a_restart(opener, new_recorder):
    recorder = new_recorder()
    session = await opener(recorder)
    running = asyncio.ensure_future(session.prompt("stubborn", idle_limit=IDLE))
    await eventually(lambda: recorder.thought() == "stuck")

    assert await session.cancel(grace=0.3) is False

    assert session.needs_restart
    assert not session.reusable
    running.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await running


async def test_an_agent_that_dies_mid_turn_fails_the_prompt_and_leaves_its_stderr_behind(opener):
    session = await opener()

    with pytest.raises(ConnectionError) as caught:
        await session.prompt("die", idle_limit=10.0)

    assert classify_turn_error(caught.value) == PROMPT_ERROR
    # A lost connection is worth a retry, but only on a new process: the session is no longer reusable as it is.
    assert is_retriable(caught.value) is True
    await eventually(lambda: not session.alive)
    assert not session.reusable
    await eventually(lambda: "scripted crash" in session.stderr_tail)


async def test_the_agent_gets_the_default_environment_and_what_was_passed_and_nothing_of_the_hosts(opener, new_recorder):
    recorder = new_recorder()
    session = await opener(recorder, env={"AGENT_TOKEN": "abc"})

    await session.prompt("env", idle_limit=IDLE)

    names = set(json.loads(recorder.said()))
    host_only = set(os.environ) - set(default_environment()) - {"AGENT_TOKEN"}
    assert host_only, "the host has no variable outside the default set, so this would prove nothing"
    assert {"AGENT_TOKEN", "MINIMAL_ACP_STATE"} <= names
    assert not host_only & names
    assert not {"SECRET_KEY", "POSTGRES_PASSWORD"} & names


async def test_the_agent_works_in_the_directory_it_was_given(opener, new_recorder, tmp_path):
    recorder = new_recorder()
    session = await opener(recorder)

    await session.prompt("cwd", idle_limit=IDLE)

    assert os.path.samefile(json.loads(recorder.said()), tmp_path)
