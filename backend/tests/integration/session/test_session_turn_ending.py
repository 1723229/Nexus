"""Ending, waiting, cancelling and retrying a turn, on the real test-stack PostgreSQL."""

from datetime import UTC, datetime

import pytest

from src.modules.common.exceptions import ResourceNotFoundError, ValidationError
from src.modules.session import turns
from src.modules.session.turns import TurnBusyError, TurnStatus

T0 = datetime(2026, 1, 1, tzinfo=UTC)


async def running(in_session, make_conversation, owner="a"):
    conversation_id = await make_conversation()
    turn, _ = await in_session(turns.create, conversation_id, "mock", input_message_id="m1")
    assert await in_session(turns.claim, turn.id, owner, now=T0) is not None
    return conversation_id, turn.id


async def test_the_owner_ends_a_turn_and_its_lease_goes(in_session, stored_turn, make_conversation):
    _, turn_id = await running(in_session, make_conversation)

    ended = await in_session(turns.finish, turn_id, "a", TurnStatus.SUCCEEDED, stop_reason="end_turn", now=T0)

    row = await stored_turn(turn_id)
    assert ended is True
    assert (row.status, row.stop_reason, row.lease_owner, row.lease_expires_at) == ("succeeded", "end_turn", None, None)
    assert row.finished_at == T0


async def test_a_worker_that_does_not_hold_the_turn_cannot_end_it(in_session, stored_turn, make_conversation):
    _, turn_id = await running(in_session, make_conversation)

    assert await in_session(turns.finish, turn_id, "b", TurnStatus.SUCCEEDED) is False

    assert (await stored_turn(turn_id)).status == "running"


async def test_a_turn_ends_once_and_the_first_ending_stands(in_session, stored_turn, make_conversation):
    _, turn_id = await running(in_session, make_conversation)
    first = await in_session(turns.finish, turn_id, "a", TurnStatus.FAILED, error_code="boom", error_message="broke")

    second = await in_session(turns.finish, turn_id, "a", TurnStatus.SUCCEEDED)

    row = await stored_turn(turn_id)
    assert (first, second) == (True, False)
    assert (row.status, row.error_code, row.error_message) == ("failed", "boom", "broke")


async def test_only_a_final_state_can_end_a_turn(in_session, make_conversation):
    _, turn_id = await running(in_session, make_conversation)

    with pytest.raises(ValueError, match="final"):
        await in_session(turns.finish, turn_id, "a", TurnStatus.RUNNING)


async def test_an_ended_turn_frees_the_conversation(in_session, make_conversation):
    conversation_id, turn_id = await running(in_session, make_conversation)
    await in_session(turns.finish, turn_id, "a", TurnStatus.SUCCEEDED)

    _, created = await in_session(turns.create, conversation_id, "mock")

    assert created is True


async def test_a_turn_waiting_for_the_user_keeps_its_lease_and_can_resume_or_end(in_session, stored_turn, make_conversation):
    _, turn_id = await running(in_session, make_conversation)

    assert await in_session(turns.set_waiting, turn_id, "b", True) is False
    assert await in_session(turns.set_waiting, turn_id, "a", True) is True
    assert (await stored_turn(turn_id)).status == "waiting_user"
    assert await in_session(turns.set_waiting, turn_id, "a", True) is False
    assert await in_session(turns.heartbeat, turn_id, "a", now=T0) is True
    assert await in_session(turns.set_waiting, turn_id, "a", False) is True
    assert (await stored_turn(turn_id)).status == "running"
    await in_session(turns.set_waiting, turn_id, "a", True)
    assert await in_session(turns.finish, turn_id, "a", TurnStatus.FAILED, error_code="x") is True


async def test_cancelling_a_queued_turn_ends_it_at_once_and_it_cannot_be_claimed(in_session, stored_turn, make_conversation):
    conversation_id = await make_conversation()
    turn, _ = await in_session(turns.create, conversation_id, "mock")

    assert await in_session(turns.request_cancel, turn.id, now=T0) is TurnStatus.CANCELLED

    row = await stored_turn(turn.id)
    assert (row.status, row.cancel_requested, row.error_code, row.finished_at) == ("cancelled", True, "cancelled", T0)
    assert await in_session(turns.claim, turn.id, "a") is None
    _, created = await in_session(turns.create, conversation_id, "mock")
    assert created is True


async def test_cancelling_a_running_turn_flags_it_for_its_worker_and_leaves_its_state(
    in_session, stored_turn, make_conversation
):
    _, turn_id = await running(in_session, make_conversation)

    assert await in_session(turns.request_cancel, turn_id) is TurnStatus.RUNNING
    assert await in_session(turns.request_cancel, turn_id) is TurnStatus.RUNNING

    row = await stored_turn(turn_id)
    assert (row.status, row.cancel_requested) == ("running", True)
    assert await in_session(turns.finish, turn_id, "a", TurnStatus.CANCELLED, error_code="cancelled") is True
    assert await in_session(turns.request_cancel, turn_id) is TurnStatus.CANCELLED


async def test_cancelling_a_turn_that_waits_for_the_user_flags_it(in_session, stored_turn, make_conversation):
    _, turn_id = await running(in_session, make_conversation)
    await in_session(turns.set_waiting, turn_id, "a", True)

    assert await in_session(turns.request_cancel, turn_id) is TurnStatus.WAITING_USER

    assert (await stored_turn(turn_id)).cancel_requested is True


async def test_cancelling_an_ended_turn_changes_nothing(in_session, stored_turn, make_conversation):
    _, turn_id = await running(in_session, make_conversation)
    await in_session(turns.finish, turn_id, "a", TurnStatus.SUCCEEDED)

    assert await in_session(turns.request_cancel, turn_id) is TurnStatus.SUCCEEDED

    row = await stored_turn(turn_id)
    assert (row.status, row.cancel_requested) == ("succeeded", False)


async def test_cancelling_a_turn_that_does_not_exist_is_not_found(in_session):
    with pytest.raises(ResourceNotFoundError):
        await in_session(turns.request_cancel, 2_000_000_000)


async def test_only_a_failed_or_cancelled_turn_can_be_retried(in_session, make_conversation):
    _, turn_id = await running(in_session, make_conversation)

    with pytest.raises(ValidationError, match="failed or cancelled"):
        await in_session(turns.retry, turn_id)


async def test_a_retry_is_a_new_turn_one_attempt_later_with_the_same_input(in_session, stored_turn, make_conversation):
    conversation_id, turn_id = await running(in_session, make_conversation)
    await in_session(turns.finish, turn_id, "a", TurnStatus.FAILED, error_code="boom")

    again, created = await in_session(turns.retry, turn_id)

    row = await stored_turn(again.id)
    assert created is True
    assert again.id != turn_id
    assert (row.attempt, row.status, row.input_message_id, row.provider, row.conversation_id) == (
        2,
        "queued",
        "m1",
        "mock",
        conversation_id,
    )


async def test_a_cancelled_turn_can_be_retried_but_not_while_another_turn_is_unfinished(in_session, make_conversation):
    _, turn_id = await running(in_session, make_conversation)
    await in_session(turns.finish, turn_id, "a", TurnStatus.CANCELLED, error_code="cancelled")
    await in_session(turns.retry, turn_id)

    with pytest.raises(TurnBusyError):
        await in_session(turns.retry, turn_id)


async def test_a_retry_with_the_same_key_returns_the_same_turn(in_session, make_conversation):
    _, turn_id = await running(in_session, make_conversation)
    await in_session(turns.finish, turn_id, "a", TurnStatus.FAILED, error_code="boom")

    first, created_first = await in_session(turns.retry, turn_id, idempotency_key="r")
    second, created_second = await in_session(turns.retry, turn_id, idempotency_key="r")

    assert (created_first, created_second) == (True, False)
    assert second.id == first.id


async def test_retrying_a_turn_that_does_not_exist_is_not_found(in_session):
    with pytest.raises(ResourceNotFoundError):
        await in_session(turns.retry, 2_000_000_000)
