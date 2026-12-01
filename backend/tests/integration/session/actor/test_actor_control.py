"""The session actor under control: a cancel, an agent that ignores it, a silent agent, a permission decision."""

import asyncio

from src.modules.session import turns


async def test_cancelling_a_running_turn_stops_the_agent_and_keeps_what_it_said(harness, in_session, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "chunks start\nhang")
    running = asyncio.ensure_future(harness.actor().run(turn_id))
    await harness.until(harness.reasoning_open)

    await in_session(turns.request_cancel, turn_id)
    await asyncio.wait_for(running, 30)

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.stop_reason, turn.error_code) == ("cancelled", "cancelled", "cancelled")
    (reply,) = await harness.replies(conversation_id)
    assert (reply.content, reply.error) == ("start", None)
    events = await harness.events(conversation_id)
    assert harness.kinds(events) == ["turn_started", "assistant_text", "assistant_reasoning", "turn_finished"]
    assert harness.payload(events[-1])["status"] == "cancelled"
    assert (await harness.row(conversation_id)).session_status == "idle"


async def test_a_turn_cancelled_while_queued_is_never_run(harness, in_session, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "chunks never")
    await in_session(turns.request_cancel, turn_id)

    await harness.actor().run(turn_id)

    assert (await stored_turn(turn_id)).status == "cancelled"
    assert await harness.replies(conversation_id) == []
    assert await harness.events(conversation_id) == []
    assert (await harness.row(conversation_id)).provider_session_id is None


async def test_an_agent_that_ignores_the_cancel_does_not_hold_the_turn_up(harness, in_session, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "stubborn")
    running = asyncio.ensure_future(harness.actor().run(turn_id))
    await harness.until(harness.reasoning_open)

    await in_session(turns.request_cancel, turn_id)
    await asyncio.wait_for(running, 30)

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code, turn.lease_owner) == ("cancelled", "cancelled", None)


async def test_a_silent_agent_ends_the_turn_as_failed_once_the_idle_window_passes(harness, stored_turn):
    conversation_id = await harness.conversation()

    turn_id = await harness.run(conversation_id, "hang", actor=harness.actor(idle_limit=1.0))

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code) == ("failed", "acp_idle_timeout")
    assert "silent" in turn.error_message


async def test_a_permission_request_waits_for_a_decision_written_to_the_journal(harness, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "permission call_9")
    running = asyncio.ensure_future(harness.actor().run(turn_id))
    await harness.until(lambda: harness.has_event(conversation_id, "permission_requested"))
    await harness.until(lambda: harness.has_status(turn_id, "waiting_user"))
    assert not running.done()

    await harness.decide(conversation_id, turn_id, "call_9:1", "allow-once")
    await asyncio.wait_for(running, 30)

    assert (await stored_turn(turn_id)).status == "succeeded"
    (reply,) = await harness.replies(conversation_id)
    assert reply.content == "selected:allow-once"
    kinds = harness.kinds(await harness.events(conversation_id))
    assert kinds == [
        "turn_started",
        "permission_requested",
        "permission_decision",
        "permission_resolved",
        "assistant_text",
        "turn_finished",
    ]


async def test_a_cancel_the_permission_gate_saw_first_still_ends_the_turn_cancelled(harness, in_session, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "permission call_7")
    # The supervisor looks at the cancel flag once a minute here, so only the permission gate can have seen it.
    running = asyncio.ensure_future(harness.actor(supervisor_poll=60.0).run(turn_id))
    await harness.until(lambda: harness.has_status(turn_id, "waiting_user"))

    await in_session(turns.request_cancel, turn_id)
    await asyncio.wait_for(running, 30)

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code) == ("cancelled", "cancelled")
    events = await harness.events(conversation_id)
    resolved = next(event for event in events if event.event_type == "permission_resolved")
    assert harness.payload(resolved)["outcome"] == "cancelled"
    assert harness.payload(events[-1])["status"] == "cancelled"
