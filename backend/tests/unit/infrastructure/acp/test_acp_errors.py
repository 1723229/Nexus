"""Error classification and the retry rule, on the exception types the ACP SDK really raises."""

import pytest
from acp.exceptions import RequestError

from src.infrastructure.acp import errors
from src.infrastructure.acp.idle import IdleTimeoutError
from src.infrastructure.acp.security import SecretMasker


def test_the_explicit_auth_code_means_credentials_are_needed():
    error = RequestError.auth_required()

    assert errors.classify_init_error(error) == errors.AUTH_REQUIRED
    assert errors.classify_turn_error(error) == errors.AUTH_REQUIRED


def test_an_internal_error_that_hides_an_upstream_401_is_an_auth_failure():
    error = RequestError.internal_error({"details": "upstream returned 401 Unauthorized"})

    assert errors.classify_turn_error(error) == errors.AUTH_REQUIRED


def test_a_plain_internal_error_is_a_prompt_error():
    assert errors.classify_turn_error(RequestError.internal_error()) == errors.PROMPT_ERROR


def test_a_policy_refusal_has_its_own_code():
    error = RequestError.internal_error({"message": "Blocked by the usage policy"})

    assert errors.classify_turn_error(error) == errors.USAGE_POLICY


def test_an_idle_timeout_has_its_own_code():
    assert errors.classify_turn_error(IdleTimeoutError("silent")) == errors.IDLE_TIMEOUT


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (TimeoutError("slow"), errors.STARTUP_TIMEOUT),
        (FileNotFoundError("no dsh"), errors.SPAWN_ERROR),
        (PermissionError("denied"), errors.SPAWN_ERROR),
        (RequestError.invalid_params(), errors.INIT_ERROR),
    ],
)
def test_startup_failures_are_told_apart(error, code):
    assert errors.classify_init_error(error) == code


@pytest.mark.parametrize(
    "error",
    [ConnectionResetError("reset"), BrokenPipeError("broken"), EOFError("eof"), RequestError.internal_error()],
)
def test_transient_failures_are_retried(error):
    assert errors.is_retriable(error) is True


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("slow"),
        IdleTimeoutError("silent"),
        FileNotFoundError("no dsh"),
        RequestError.invalid_params(),
        RequestError.auth_required(),
        RequestError.internal_error({"details": "invalid api key"}),
        ValueError("bug"),
    ],
)
def test_permanent_failures_are_not_retried(error):
    assert errors.is_retriable(error) is False


def test_the_detail_keeps_code_message_and_data_and_hides_secrets():
    error = RequestError.internal_error({"details": "bad key sk-live-12345"})

    detail = errors.error_detail(error, SecretMasker(["sk-live-12345"]))

    assert detail == "[-32603] Internal error: bad key [REDACTED]"


def test_the_detail_is_capped():
    assert len(errors.error_detail(ValueError("x" * 1000))) == 500
