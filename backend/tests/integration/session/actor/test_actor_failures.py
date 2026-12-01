"""The session actor when a turn goes wrong: the agent fails, a transient error is retried, the turn cannot start."""

import json

from src.infrastructure.acp.providers import ProviderRegistry, ProviderSpec
from src.modules.agent.models import ProviderCredential
from src.modules.session import turns


async def test_a_failing_prompt_ends_the_turn_as_failed_with_the_code_and_the_reason(harness, stored_turn):
    conversation_id = await harness.conversation()

    turn_id = await harness.run(conversation_id, "chunks partial\nerror -32602")

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code) == ("failed", "acp_prompt_error")
    assert turn.error_message.startswith("[-32602]")
    (reply,) = await harness.replies(conversation_id)
    assert (reply.content, reply.error) == ("partial", turn.error_message)
    events = await harness.events(conversation_id)
    assert harness.kinds(events) == ["turn_started", "session_error", "assistant_text", "turn_finished"]
    assert harness.payload(events[2])["complete"] is False
    assert (await harness.row(conversation_id)).last_error_code == "acp_prompt_error"


async def test_a_transient_failure_is_retried_on_the_same_session_and_the_new_attempt_is_stored(harness, stored_turn):
    conversation_id = await harness.conversation()
    actor = harness.actor(retry_delays=(0.05,))

    turn_id = await harness.run(conversation_id, "error-once -32603\nchunks recovered", actor=actor)

    assert (await stored_turn(turn_id)).status == "succeeded"
    events = await harness.events(conversation_id)
    assert harness.kinds(events) == ["turn_started", "turn_retry", "assistant_text", "turn_finished"]
    assert harness.payload(events[1])["code"] == "acp_prompt_error"
    assert (events[2].attempt_number, harness.payload(events[2])["text"]) == (2, "recovered")
    (reply,) = await harness.replies(conversation_id)
    assert reply.content == "recovered"


async def test_an_agent_that_keeps_dying_fails_the_turn_once_the_retries_run_out(harness, stored_turn):
    conversation_id = await harness.conversation()
    actor = harness.actor(retry_delays=(0.05, 0.05))

    turn_id = await harness.run(conversation_id, "die", actor=actor)

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code) == ("failed", "acp_prompt_error")
    events = await harness.events(conversation_id)
    assert harness.kinds(events) == ["turn_started", "turn_retry", "turn_retry", "session_error", "turn_finished"]
    assert [event.attempt_number for event in events if event.event_type == "turn_retry"] == [1, 2]


async def test_a_provider_that_is_not_enabled_ends_the_turn_before_any_agent_starts(harness, stored_turn):
    conversation_id = await harness.conversation()
    actor = harness.actor(registry=ProviderRegistry([ProviderSpec("other", "Other", ("unused",))]))

    turn_id = await harness.run(conversation_id, "chunks hi", actor=actor)

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code) == ("failed", "provider_unavailable")
    (reply,) = await harness.replies(conversation_id)
    assert (reply.content, reply.error) == ("", turn.error_message)
    assert harness.kinds(await harness.events(conversation_id)) == ["turn_finished"]
    assert (await harness.row(conversation_id)).provider_session_id is None


async def test_a_turn_with_no_user_message_ends_as_failed(harness, in_session, stored_turn):
    conversation_id = await harness.conversation()
    turn, _ = await in_session(turns.create, conversation_id, "mock")

    await harness.actor().run(turn.id)

    assert (await stored_turn(turn.id)).error_code == "missing_prompt"
    assert harness.kinds(await harness.events(conversation_id)) == ["turn_finished"]


async def test_a_file_that_cannot_be_attached_ends_the_turn_without_a_session(harness, stored_turn):
    conversation_id = await harness.conversation()

    turn_id = await harness.run(conversation_id, "chunks hi", files_json=json.dumps([{"file_id": 2_000_000_000}]))

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code) == ("failed", "attachment_error")
    assert "not found" in turn.error_message
    assert harness.kinds(await harness.events(conversation_id)) == ["turn_started", "turn_finished"]
    assert (await harness.row(conversation_id)).provider_session_id is None


async def test_a_stored_credential_that_cannot_be_read_ends_the_turn_before_any_agent_starts(
    harness, session_factory, stored_turn
):
    conversation_id = await harness.conversation()
    async with session_factory() as db:
        db.add(
            ProviderCredential(
                user_id=(await harness.row(conversation_id)).created_by,
                provider="mock",
                label="old",
                secret_ciphertext="garbage",
                env_var="AGENT_TOKEN",
            )
        )
        await db.commit()

    turn_id = await harness.run(conversation_id, "chunks hi")

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code) == ("failed", "credential_error")
    assert "cannot be read" in turn.error_message
    assert (await harness.row(conversation_id)).provider_session_id is None
