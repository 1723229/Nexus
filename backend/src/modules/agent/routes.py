import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from sqlalchemy import select

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.config.settings import settings
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.exceptions import ValidationError
from ..common.pagination import MAX_INTEGER_ID, IntIdDep, ItemsPerPageDep, PageDep
from .dependencies import AgentServiceDep
from .models import AgentVersion
from .schemas import (
    AgentCreate,
    AgentUpdate,
    AgentVersionCreate,
    AgentVersionRead,
    ProviderCredentialCreate,
    ProviderCredentialRead,
)

router = APIRouter(tags=["Agents"])
credentials_router = APIRouter(tags=["Provider Credentials"])


def _agent_id(value: str) -> int:
    """Translate LibreChat's stable ``agent_<id>`` identity to the row key.

    The relational key remains private to the API.  Numeric values are accepted
    during the transition so existing bookmarks and conversations keep working.
    """
    raw = value.removeprefix("agent_")
    if not raw.isdigit():
        raise ValidationError("agent id must be agent_<number>")
    parsed = int(raw)
    if parsed < 1 or parsed > MAX_INTEGER_ID:
        raise ValidationError("agent id is outside the supported range")
    return parsed


@router.get("/categories")
async def agent_categories(principal: CurrentPrincipalDep) -> list[dict[str, Any]]:
    return [{"value": "all", "label": "All agents", "count": 0}]


@router.get("/tools")
async def agent_tools(principal: CurrentPrincipalDep) -> list[dict[str, Any]]:
    return []


@router.get("/handoff-targets")
async def agent_handoff_targets(principal: CurrentPrincipalDep) -> list[dict[str, Any]]:
    return []


@router.get("/actions")
async def list_actions(principal: CurrentPrincipalDep) -> list[dict[str, Any]]:
    """Return the configured action catalog in the native client shape."""
    return []


@router.get("/actions/{agent_id}")
async def list_agent_actions(agent_id: str, principal: CurrentPrincipalDep) -> list[dict[str, Any]]:
    """Return actions attached to an agent.

    The first schema has no persisted action attachments, so a valid agent has an
    authoritative empty collection until an action provider is configured.
    """
    _agent_id(agent_id)
    return []


async def _native_agent(agent: Any, db: AsyncSessionDep) -> dict[str, Any]:
    """Project the platform agent record into LibreChat's native wire shape."""
    stored = await db.scalar(
        select(AgentVersion)
        .where(AgentVersion.agent_id == agent.id, AgentVersion.published.is_(True))
        .order_by(AgentVersion.version.desc())
    )
    config: dict[str, Any] = {}
    if stored is not None:
        try:
            loaded = json.loads(stored.config_json)
            if isinstance(loaded, dict):
                config = loaded
        except json.JSONDecodeError:
            config = {}
    created = agent.created_at
    if isinstance(created, datetime):
        created_at = int((created.replace(tzinfo=UTC).timestamp()) * 1000)
    else:
        created_at = 0
    model = config.get("model") or settings.LLM_MODEL or "platform-default"
    return {
        "_id": f"agent_{agent.id}",
        "id": f"agent_{agent.id}",
        "name": agent.name,
        "author": str(agent.created_by),
        "description": agent.description,
        "created_at": created_at,
        "createdAt": created_at,
        "updatedAt": created_at,
        "avatar": config.get("avatar"),
        "provider": agent.provider,
        "model": model,
        "model_parameters": config.get("model_parameters", {}),
        "instructions": config.get("instructions"),
        "tools": config.get("tools", []),
        "tool_resources": config.get("tool_resources", {}),
        "conversation_starters": config.get("conversation_starters", []),
        "skills": config.get("skills", []),
        "skills_enabled": config.get("skills_enabled", False),
        "memory_scope": config.get("memory_scope", "user"),
        "version": stored.version if stored is not None else 1,
        "isEditable": True,
    }


@router.get("", include_in_schema=False)
@router.get("/")
async def list_agents(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: AgentServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 100,
    limit: int | None = None,
    cursor: str | None = None,
) -> dict[str, Any]:
    agents = await service.list_agents(principal.user_id, db)
    requested_limit = max(1, min(limit or items_per_page, 100))
    offset = 0
    if cursor:
        try:
            offset = max(0, int(cursor))
        except ValueError as error:
            raise ValueError("cursor must be an integer") from error
    elif page > 1:
        offset = (page - 1) * requested_limit
    page_agents = agents[offset : offset + requested_limit]
    data = [await _native_agent(agent, db) for agent in page_agents]
    next_offset = offset + len(page_agents)
    return {
        "object": "list",
        "data": data,
        "first_id": data[0]["id"] if data else "",
        "last_id": data[-1]["id"] if data else "",
        "has_more": next_offset < len(agents),
        **({"after": str(next_offset)} if next_offset < len(agents) else {}),
    }


@router.post("", status_code=201, include_in_schema=False)
@router.post("/", status_code=201)
async def create_agent(
    values: AgentCreate, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: AgentServiceDep
) -> dict[str, Any]:
    agent = await service.create(values, principal.user_id, db)
    return await _native_agent(agent, db)


@router.get("/{agent_id}")
async def get_agent(
    agent_id: str, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: AgentServiceDep
) -> dict[str, Any]:
    agent = await service._agent(_agent_id(agent_id), principal.user_id, db)
    return await _native_agent(agent, db)


@router.get("/{agent_id}/expanded")
async def get_expanded_agent(
    agent_id: str, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: AgentServiceDep
) -> dict[str, Any]:
    agent = await service._agent(_agent_id(agent_id), principal.user_id, db)
    return await _native_agent(agent, db)


@router.patch("/{agent_id}")
async def update_agent(
    agent_id: str,
    values: AgentUpdate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: AgentServiceDep,
) -> dict[str, Any]:
    agent = await service.update(_agent_id(agent_id), values, principal.user_id, db)
    return await _native_agent(agent, db)


@router.delete("/{agent_id}", status_code=204)
async def delete_agent(
    agent_id: str, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: AgentServiceDep
) -> None:
    await service.delete(_agent_id(agent_id), principal.user_id, db)


@router.get("/{agent_id}/versions", response_model=list[AgentVersionRead])
async def list_agent_versions(
    agent_id: str, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: AgentServiceDep
) -> list[AgentVersionRead]:
    numeric_agent_id = _agent_id(agent_id)
    versions = await service.versions(numeric_agent_id, principal.user_id, db)
    return [
        AgentVersionRead(
            id=version.id,
            agent_id=version.agent_id,
            version=version.version,
            config=json.loads(version.config_json),
            published=version.published,
            created_at=version.created_at,
        )
        for version in versions
    ]


@router.post("/{agent_id}/versions", response_model=AgentVersionRead, status_code=201)
async def create_agent_version(
    agent_id: str,
    values: AgentVersionCreate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: AgentServiceDep,
) -> AgentVersionRead:
    numeric_agent_id = _agent_id(agent_id)
    version = await service.create_version(numeric_agent_id, values, principal.user_id, db)
    return AgentVersionRead(
        id=version.id,
        agent_id=version.agent_id,
        version=version.version,
        config=json.loads(version.config_json),
        published=version.published,
        created_at=version.created_at,
    )


@router.post("/{agent_id}/versions/{version_id}/publish", response_model=AgentVersionRead)
async def publish_agent_version(
    agent_id: str,
    version_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: AgentServiceDep,
) -> AgentVersionRead:
    version = await service.publish_version(_agent_id(agent_id), version_id, principal.user_id, db)
    return AgentVersionRead(
        id=version.id,
        agent_id=version.agent_id,
        version=version.version,
        config=json.loads(version.config_json),
        published=version.published,
        created_at=version.created_at,
    )


@router.post("/{agent_id}/test")
async def test_agent(
    agent_id: str, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: AgentServiceDep
) -> dict[str, object]:
    return await service.test(_agent_id(agent_id), principal.user_id, db)


@credentials_router.get("/", response_model=list[ProviderCredentialRead])
async def list_credentials(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: AgentServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 100,
) -> list[ProviderCredentialRead]:
    credentials = await service.credentials(principal.user_id, db)
    return [ProviderCredentialRead.model_validate(credential, from_attributes=True) for credential in credentials]


@credentials_router.post("/", response_model=ProviderCredentialRead, status_code=201)
async def add_credential(
    values: ProviderCredentialCreate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: AgentServiceDep,
) -> ProviderCredentialRead:
    credential = await service.add_credential(values, principal.user_id, db)
    return ProviderCredentialRead.model_validate(credential, from_attributes=True)
