"""Account preferences exposed by the platform."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from nexus.agent_server.dependencies import get_settings_store
from nexus.agent_server.persistence import FileSettingsStore, PersistedSettings
from nexus.sdk.settings import export_agent_settings_schema
from pydantic import ConfigDict, Field

from ...infrastructure.auth.dependencies import get_current_principal
from ..common.schemas import EncodableText

router = APIRouter(prefix="/api/settings", tags=["Preferences"], dependencies=[Depends(get_current_principal)])
Store = Annotated[FileSettingsStore, Depends(get_settings_store)]


class Preferences(EncodableText):
    model_config = ConfigDict(extra="forbid")


class Memory(Preferences):
    load_memory: bool


class AgentPreferences(Preferences):
    agent_context: Memory


class Misc(Preferences):
    app_preferences: dict[str, Any] = Field(default_factory=dict)


class Changes(Preferences):
    agent_settings_diff: AgentPreferences | None = None
    misc_settings_diff: Misc | None = None


APP_FIELDS = {
    "language",
    "user_consents_to_analytics",
    "enable_sound_notifications",
    "git_user_name",
    "git_user_email",
    "workspace_file_discovery",
    "home_pinned_automations",
}


def public_settings(settings):
    context = settings.agent_settings.agent_context
    prefs = settings.misc_settings.get("app_preferences", {})
    return {
        "agent_settings": {"agent_context": {"load_memory": bool(context and context.load_memory)}},
        "conversation_settings": {},
        "misc_settings": {"app_preferences": {k: prefs[k] for k in APP_FIELDS if k in prefs}},
    }


@router.get("")
def read_preferences(store: Store):
    return public_settings(store.load_existing() or PersistedSettings())


@router.patch("")
def change_preferences(payload: Changes, store: Store):
    changes = payload.model_dump(exclude_none=True)
    if not changes or (payload.misc_settings_diff and set(payload.misc_settings_diff.app_preferences) - APP_FIELDS):
        raise HTTPException(422, "Unsupported preference.")

    def apply(current):
        current.update(changes)
        return current

    return public_settings(store.update(apply))


@router.get("/experimental")
def platform_features():
    return [
        {
            "key": "conversation_mentions",
            "label": "Conversation mentions",
            "description": "Link to a conversation you can access from the composer.",
            "enabled": True,
        }
    ]


@router.get("/agent-schema")
def memory_schema():
    schema = export_agent_settings_schema()
    sections = [
        section.model_copy(
            update={"fields": [f for f in section.fields if f.key == "agent_context.load_memory"], "variant": None}
        )
        for section in schema.sections
        if section.key == "agent_context"
    ]
    return {"model_name": "Preferences", "sections": sections}


@router.get("/conversation-schema")
def conversation_schema():
    return {"model_name": "Preferences", "sections": []}
