import pytest

from src.modules.conversation.engine_status import ENGINE_QUIET, may_be_taken

ENGINE_STATUSES = (
    "idle",
    "running",
    "paused",
    "waiting_for_confirmation",
    "finished",
    "error",
    "stuck",
    "deleting",
)


@pytest.mark.parametrize("status", ["idle", "paused", "finished", "error", "stuck"])
def test_a_quiet_conversation_may_lose_its_sandbox(status: str) -> None:
    assert may_be_taken(status) is True


@pytest.mark.parametrize("status", ["running", "waiting_for_confirmation", "deleting"])
def test_a_busy_conversation_keeps_its_sandbox(status: str) -> None:
    assert may_be_taken(status) is False


def test_a_conversation_the_engine_does_not_know_is_left_alone() -> None:
    assert may_be_taken(None) is False


def test_an_unrecognised_status_is_left_alone() -> None:
    assert may_be_taken("something-new") is False
    assert may_be_taken("") is False


def test_every_engine_status_is_either_quiet_or_kept() -> None:
    decided = {status: may_be_taken(status) for status in ENGINE_STATUSES}

    assert {status for status, taken in decided.items() if taken} == ENGINE_QUIET
