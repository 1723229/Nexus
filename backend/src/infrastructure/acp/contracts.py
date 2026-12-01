"""Typed view of what an ACP agent reports about itself and its session.

Adapted from OpenHands software-agent-sdk (MIT), openhands-sdk/openhands/sdk/agent/acp_contracts.py and
acp_models.py.  Changes: plain dataclasses over this SDK's schema models; option groups are flattened (dsh
groups its model options); and session restore is negotiated between session/resume and session/load, since an
agent may offer either, both or neither.  Everything that probes attributes by name stays in this module.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

MODEL_CATEGORY = "model"
THOUGHT_LEVEL_CATEGORY = "thought_level"
RESUME = "resume"
LOAD = "load"


def _first(obj: Any, *names: str) -> Any:
    """The first attribute or key of ``obj`` that is present and not None."""
    for name in names:
        value = obj.get(name) if isinstance(obj, Mapping) else getattr(obj, name, None)
        if value is not None:
            return value
    return None


@dataclass(frozen=True, slots=True)
class OptionValue:
    """One selectable value of a config option.  An empty ``value`` is meaningful: dsh uses it for the default."""

    value: str
    name: str
    group: str | None = None


def option_label(item: OptionValue, values: Iterable[OptionValue]) -> str:
    """What a person and the chat client call a value: its name, or ``group/name`` where two values share a name.

    An agent's own value can be unreadable (dsh spells a model as a JSON array of platform and name), and the chat client
    keeps one string per choice, so that string is the label and the server maps it back with ``resolve_option``.
    """
    if sum(1 for other in values if other.name == item.name) <= 1:
        return item.name
    return f"{item.group}/{item.name}" if item.group else item.value


def option_labels(values: Sequence[OptionValue]) -> list[str]:
    return [option_label(item, values) for item in values]


def resolve_option(chosen: str, values: Sequence[OptionValue]) -> str:
    """The agent's value for a choice named by its value or by its label; a name that matches neither comes back as it is."""
    for item in values:
        if item.value == chosen:
            return item.value
    for item in values:
        if option_label(item, values) == chosen:
            return item.value
    return chosen


@dataclass(frozen=True, slots=True)
class SelectOption:
    id: str
    name: str
    category: str | None
    current_value: str | None
    values: tuple[OptionValue, ...]


def _option_value(raw: Any, group: str | None) -> OptionValue | None:
    value = _first(raw, "value")
    if not isinstance(value, str):
        return None
    name = _first(raw, "name")
    return OptionValue(value, name if isinstance(name, str) and name else value, group)


def _flatten(raw_options: Iterable[Any]) -> tuple[OptionValue, ...]:
    values: list[OptionValue | None] = []
    for raw in raw_options:
        group = _first(raw, "group")
        nested = _first(raw, "options")
        if group is not None and nested is not None:
            values.extend(_option_value(inner, str(group)) for inner in nested)
        else:
            values.append(_option_value(raw, None))
    return tuple(value for value in values if value is not None)


def read_select_options(response: Any) -> tuple[SelectOption, ...]:
    """The select-type config options of a session response; boolean options are not read."""
    selects: list[SelectOption] = []
    for raw in _first(response, "config_options", "configOptions") or ():
        option_id = _first(raw, "id")
        options = _first(raw, "options")
        if not isinstance(option_id, str) or options is None or _first(raw, "type") not in (None, "select"):
            continue
        name = _first(raw, "name")
        category = _first(raw, "category")
        current = _first(raw, "current_value", "currentValue")
        selects.append(
            SelectOption(
                id=option_id,
                name=name if isinstance(name, str) else option_id,
                category=category if isinstance(category, str) else None,
                current_value=current if isinstance(current, str) else None,
                values=_flatten(options),
            )
        )
    return tuple(selects)


@dataclass(frozen=True, slots=True)
class SessionOptions:
    """The model and reasoning-effort choices a session offers, found by category rather than by label."""

    model_option_id: str | None = None
    models: tuple[OptionValue, ...] = ()
    current_model: str | None = None
    effort_option_id: str | None = None
    efforts: tuple[OptionValue, ...] = ()
    current_effort: str | None = None


def read_session_options(response: Any) -> SessionOptions:
    selects = read_select_options(response)
    model = next((o for o in selects if o.category == MODEL_CATEGORY), None) or next(
        (o for o in selects if o.id == "model"), None
    )
    effort = next((o for o in selects if o.category == THOUGHT_LEVEL_CATEGORY), None)
    return SessionOptions(
        model_option_id=model.id if model else None,
        models=model.values if model else (),
        current_model=model.current_value if model else None,
        effort_option_id=effort.id if effort else None,
        efforts=effort.values if effort else (),
        current_effort=effort.current_value if effort else None,
    )


@dataclass(frozen=True, slots=True)
class AgentFeatures:
    """What the agent advertised in ``initialize``.

    ``restore`` is ``resume`` (continues a session without replaying it), ``load`` (replays it as updates) or
    None when the agent cannot reopen a session at all.
    """

    restore: str | None = None
    close: bool = False
    mcp_http: bool = False
    mcp_sse: bool = False
    additional_directories: bool = False
    system_prompt: bool = False
    image: bool = False


def read_features(initialize_response: Any) -> AgentFeatures:
    agent = _first(initialize_response, "agent_capabilities", "agentCapabilities")
    session = _first(agent, "session_capabilities", "sessionCapabilities")
    mcp = _first(agent, "mcp_capabilities", "mcpCapabilities")
    prompt = _first(agent, "prompt_capabilities", "promptCapabilities")
    restore: str | None = None
    if _first(session, "resume") is not None:
        restore = RESUME
    elif _first(agent, "load_session", "loadSession") is True:
        restore = LOAD
    return AgentFeatures(
        restore=restore,
        close=_first(session, "close") is not None,
        mcp_http=_first(mcp, "http") is True,
        mcp_sse=_first(mcp, "sse") is True,
        additional_directories=_first(session, "additional_directories", "additionalDirectories") is not None,
        system_prompt=_first(session, "system_prompt", "systemPrompt") is not None,
        image=_first(prompt, "image") is True,
    )


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """Everything the platform needs to know about a provider, stored as JSON on the conversation."""

    agent_name: str | None
    agent_version: str | None
    features: AgentFeatures
    options: SessionOptions

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def describe(initialize_response: Any, session_response: Any) -> ProviderCapabilities:
    info = _first(initialize_response, "agent_info", "agentInfo")
    name = _first(info, "name")
    version = _first(info, "version")
    return ProviderCapabilities(
        agent_name=name if isinstance(name, str) else None,
        agent_version=version if isinstance(version, str) else None,
        features=read_features(initialize_response),
        options=read_session_options(session_response),
    )
