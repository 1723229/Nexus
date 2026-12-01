"""Classification of ACP failures into stable error codes, and the rule for which ones are worth retrying.

Ported from OpenHands software-agent-sdk (MIT), openhands-sdk/openhands/sdk/agent/acp_agent.py:
``_acp_error_indicates_auth``, ``_acp_error_detail``, ``_classify_acp_init_error`` and
``_classify_acp_turn_error``.  Changes: snake_case codes, this project's secret masker in place of the SDK
secret registry, and the retry rule kept beside the classification.
"""

from __future__ import annotations

import json
import re
from typing import Any

from acp.exceptions import RequestError

from .idle import IdleTimeoutError
from .security import SecretMasker

AUTH_REQUIRED = "acp_auth_required"
STARTUP_TIMEOUT = "acp_startup_timeout"
SPAWN_ERROR = "acp_spawn_error"
INIT_ERROR = "acp_init_error"
PROMPT_ERROR = "acp_prompt_error"
IDLE_TIMEOUT = "acp_idle_timeout"
USAGE_POLICY = "usage_policy_refusal"

RETRY_DELAYS = (5.0, 15.0, 30.0)  # seconds before each retry of a transient prompt failure

_AUTH_REQUEST_CODE = -32000
_INTERNAL_ERROR_CODE = -32603  # also how servers report upstream model failures
_DETAIL_LIMIT = 500
_AUTH_HTTP_CODES = re.compile(r"\b(401|403)\b")
_AUTH_MARKERS = (
    "unauthorized",
    "invalid api key",
    "invalid_api_key",
    "invalid x-api-key",
    "expired",
    "please run /login",
    "authentication required",
    "oauth token",
    "credential",
)


def _code_and_data(exc: BaseException) -> tuple[int | None, Any]:
    code = getattr(exc, "code", None)
    return (code if isinstance(code, int) else None), getattr(exc, "data", None)


def _stringify_data(data: Any) -> str:
    """Render a ``RequestError.data`` payload as a compact string, the readable field first."""
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        for key in ("message", "details", "detail", "error"):
            value = data.get(key)
            if isinstance(value, str) and value:
                extra = data.get("codex_error_info")
                return f"{value} ({extra})" if extra else value
    try:
        return json.dumps(data, default=str)
    except (TypeError, ValueError):
        return str(data)


def _error_text(exc: BaseException) -> str:
    """Lowercased message plus data, for substring classification."""
    _, data = _code_and_data(exc)
    if isinstance(exc, RequestError):
        return f"{exc} {_stringify_data(data)}".lower()
    return str(exc).lower()


def indicates_auth(exc: BaseException) -> bool:
    """True when the failure is a credential problem.

    ``-32000`` is the explicit auth code; a ``-32603`` whose message or data carries an auth marker is an
    upstream 401 or 403 that the server collapsed into a generic internal error.
    """
    code, _ = _code_and_data(exc)
    if isinstance(exc, RequestError) and code == _AUTH_REQUEST_CODE:
        return True
    text = _error_text(exc)
    return any(marker in text for marker in _AUTH_MARKERS) or bool(_AUTH_HTTP_CODES.search(text))


def error_detail(exc: BaseException, masker: SecretMasker | None = None) -> str:
    """A human-readable, secret-free cause for an ACP failure, capped at 500 characters.

    ``RequestError`` stringifies to its message only, which loses the JSON-RPC code and the ``data`` payload
    where servers put the real cause (an upstream 401 body, a model-not-found string).  This keeps all three.
    ``data`` can echo a base URL or an auth header, so the result is masked before it leaves.
    """
    if isinstance(exc, RequestError):
        code, data = _code_and_data(exc)
        message = str(exc)
        detail = f"[{code}] {message}" if code is not None else message
        data_text = _stringify_data(data)
        if data_text and data_text != message:
            detail = f"{detail}: {data_text}"
    else:
        detail = str(exc)
    if masker is not None:
        detail = masker.mask(detail)
    return detail[:_DETAIL_LIMIT]


def classify_init_error(exc: BaseException) -> str:
    """The error code of a failure while spawning, handshaking or creating the session."""
    if indicates_auth(exc):
        return AUTH_REQUIRED
    if isinstance(exc, TimeoutError):
        return STARTUP_TIMEOUT
    if isinstance(exc, (FileNotFoundError, PermissionError)):
        return SPAWN_ERROR
    return INIT_ERROR


def classify_turn_error(exc: BaseException) -> str:
    """The error code of a failure while a prompt was running."""
    if isinstance(exc, IdleTimeoutError):
        return IDLE_TIMEOUT
    text = _error_text(exc)
    if "usage policy" in text or "content policy" in text:
        return USAGE_POLICY
    if indicates_auth(exc):
        return AUTH_REQUIRED
    return PROMPT_ERROR


def is_retriable(exc: BaseException) -> bool:
    """Whether a failed prompt may be retried on the same session.

    Connection errors and the JSON-RPC internal error are transient.  Timeouts, credential failures and spawn
    failures are not.  ``TimeoutError`` is an ``OSError``, so it is excluded before the connection check.
    """
    if isinstance(exc, (TimeoutError, FileNotFoundError, PermissionError)) or indicates_auth(exc):
        return False
    if isinstance(exc, RequestError):
        code, _ = _code_and_data(exc)
        return code == _INTERNAL_ERROR_CODE
    return isinstance(exc, (OSError, EOFError))
