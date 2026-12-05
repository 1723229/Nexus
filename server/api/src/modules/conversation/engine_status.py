"""Asking a sandbox's engine what its conversation is doing right now.

The status the database holds is written by the worker and by the gateway when it forwards a run, so it
can lag behind the engine. The reaper asks the engine itself before it stops a container.
"""

from typing import Any

import httpx

ENGINE_QUIET = frozenset({"idle", "paused", "finished", "error", "stuck"})
"""What the engine may report while its sandbox is taken away; running, waiting_for_confirmation and deleting never."""

ANSWER_TIMEOUT_SECONDS = 10


class EngineStatusError(Exception):
    """The engine did not give a usable answer; the message names the kind of failure, never the content."""


async def engine_info(client: httpx.AsyncClient, endpoint: str, key: str, conversation_id: str) -> dict[str, Any] | None:
    """What the engine says about the conversation, or ``None`` when the engine has no such conversation.

    Raises:
        EngineStatusError: The engine could not be reached, answered with an unexpected status or an unreadable body.
    """
    try:
        answered = await client.get(
            f"{endpoint}/api/conversations/{conversation_id}",
            headers={"x-session-api-key": key},
            timeout=ANSWER_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as error:
        raise EngineStatusError(type(error).__name__) from error

    if answered.status_code == 404:
        return None
    if answered.status_code != 200:
        raise EngineStatusError(f"status {answered.status_code}")

    try:
        info = answered.json()
    except ValueError as error:
        raise EngineStatusError("unreadable answer") from error

    if not isinstance(info, dict) or not isinstance(info.get("execution_status"), str):
        raise EngineStatusError("unreadable answer")

    return info


async def engine_status(client: httpx.AsyncClient, endpoint: str, key: str, conversation_id: str) -> str | None:
    """The engine's execution status of the conversation, or ``None`` when the engine has no such conversation.

    Raises:
        EngineStatusError: The engine could not be reached, answered with an unexpected status or an unreadable body.
    """
    info = await engine_info(client, endpoint, key, conversation_id)

    return None if info is None else str(info["execution_status"])


def may_be_taken(status: str | None) -> bool:
    """Whether a sandbox may be stopped given what its engine reports.

    A conversation the engine does not know is left alone: something is off, and the reconciler decides.
    """
    return status in ENGINE_QUIET
