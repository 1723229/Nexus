"""Public event representations for the platform conversation gateway."""

import json
from typing import Any

from ..conversation.status_sync import kept_metrics

PRIVATE_EVENTS = {"SystemPromptEvent", "LLMCompletionLogEvent", "TokenEvent"}


def stats(value: dict) -> dict:
    metrics = kept_metrics({"stats": value})
    return {"usage_to_metrics": {"total": metrics} if metrics else {}}


def public_event(event: Any) -> Any:
    if not isinstance(event, dict):
        return event
    kind = event.get("kind")
    if kind in PRIVATE_EVENTS:
        # Preserve the durable sequence and parent links for replay and pagination.
        base = {k: event[k] for k in ("id", "timestamp", "source", "parent_id", "seq") if k in event}
        return {**base, "kind": "ConversationStateUpdateEvent", "key": "runtime", "value": {}}
    if kind == "ConversationErrorEvent":
        detail = event.get("classification") or {}
        return {
            **event,
            "code": "ExecutionError",
            "detail": "The conversation could not complete this request.",
            "classification": {k: detail[k] for k in ("kind", "retryable", "user_action") if k in detail},
        }
    if kind != "ConversationStateUpdateEvent":
        return event
    key, value = event.get("key"), event.get("value")
    if key == "full_state" and isinstance(value, dict):
        value = {
            **({"execution_status": value["execution_status"]} if "execution_status" in value else {}),
            **({"stats": stats(value["stats"])} if isinstance(value.get("stats"), dict) else {}),
        }
    elif key == "stats" and isinstance(value, dict):
        value = stats(value)
    elif key == "agent_state" and isinstance(value, dict):
        value = {"acp_can_compact": value["acp_can_compact"]} if isinstance(value.get("acp_can_compact"), bool) else {}
    elif key not in {"execution_status", "acp_plan"}:
        key, value = "runtime", {}
    return {**event, "key": key, "value": value}


def public_page(data: Any) -> Any:
    if isinstance(data, list):
        return [public_event(item) for item in data]
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return {**data, "items": [public_event(item) for item in data["items"]]}
    return public_event(data)


def public_frame(message: str | bytes) -> str | None:
    if isinstance(message, bytes):
        try:
            message = message.decode("utf-8")
        except UnicodeDecodeError:
            return None
    try:
        frame = json.loads(message)
    except ValueError:
        return None
    if not isinstance(frame, dict):
        return None
    if frame.get("type") == "error":
        frame.update(code="RequestFailed", detail="The sandbox could not process the request.")
        return json.dumps(frame, separators=(",", ":"))
    event = frame.get("event")
    if isinstance(event, dict):
        projected = public_event(event)
        if projected is not event:
            frame["event"] = projected
            return json.dumps(frame, separators=(",", ":"), ensure_ascii=False)
    return message
