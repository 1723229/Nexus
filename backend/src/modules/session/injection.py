"""What a conversation's agent session is given besides the prompt: its agent's skills and its project's MCP servers.

Rescued from the old run executor (_skill_context, _mcp_servers) with their bugs fixed.  Skills are exactly the ones the
published agent version lists: skills enabled with an empty or missing list is zero skills, where the old code loaded every
published skill of the user.  An MCP server whose stored config cannot be read is reported, not dropped without a word and
not allowed to fail the turn.

The fingerprint says what was given, so a conversation can tell that its skills or servers changed since its session
started.  It is a keyed hash (HMAC with SECRET_KEY) of the skill ids and versions and of each server's definition with
its credentials put back, so it reveals nothing of the credentials.  Storing the same thing again does not change it,
which the ciphertext could not promise: encrypting is not repeatable.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.acp.mcp_servers import McpServerSpec, SkippedServer
from ...infrastructure.acp.skills import SkillDoc
from ...infrastructure.config.settings import get_settings
from ..agent.models import AgentVersion
from ..conversation.models import Conversation
from ..mcp.credentials import reveal, unseal
from ..mcp.models import MCPBinding, MCPServer
from ..skill.lifecycle import SkillState
from ..skill.models import Skill, SkillVersion

UNREADABLE = "the stored configuration cannot be read"


@dataclass(frozen=True, slots=True)
class LoadedSkill:
    skill_id: int
    version: int
    doc: SkillDoc


@dataclass(frozen=True, slots=True)
class Injection:
    skills: tuple[LoadedSkill, ...]
    mcp_servers: tuple[McpServerSpec, ...]
    unreadable: tuple[SkippedServer, ...]
    fingerprint: str

    @property
    def docs(self) -> list[SkillDoc]:
        return [loaded.doc for loaded in self.skills]


def _digest(*parts: object) -> str:
    """A keyed hash of ``parts``: a credential among them cannot be guessed back from the result."""
    key = get_settings().SECRET_KEY.encode()
    message = json.dumps(parts, sort_keys=True, default=str).encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def selected_skill_ids(config: Mapping[str, Any]) -> set[int]:
    """The skill ids an agent version selects: none unless skills are enabled and some are listed."""
    if config.get("skills_enabled") is not True:
        return set()
    listed = config.get("skills")
    if not isinstance(listed, list):
        return set()
    ids: set[int] = set()
    for item in listed:
        raw = str(item).removeprefix("skill_")
        if raw.isascii() and raw.isdigit() and int(raw) > 0:
            ids.add(int(raw))
    return ids


async def _agent_config(db: AsyncSession, agent_id: int) -> dict[str, Any]:
    version = await db.scalar(
        select(AgentVersion)
        .where(AgentVersion.agent_id == agent_id, AgentVersion.published.is_(True))
        .order_by(AgentVersion.version.desc())
    )
    if version is None:
        return {}
    try:
        config = json.loads(version.config_json)
    except json.JSONDecodeError:
        return {}
    return config if isinstance(config, dict) else {}


async def _skills(db: AsyncSession, conversation: Conversation) -> list[LoadedSkill]:
    if conversation.agent_id is None:
        return []
    ids = selected_skill_ids(await _agent_config(db, conversation.agent_id))
    if not ids:
        return []
    rows = (
        await db.execute(
            select(Skill, SkillVersion)
            .join(SkillVersion, SkillVersion.skill_id == Skill.id)
            .where(
                Skill.created_by == conversation.created_by,
                Skill.id.in_(ids),
                SkillVersion.state == SkillState.PUBLISHED.value,
            )
            .order_by(Skill.id, SkillVersion.version.desc())
        )
    ).all()
    latest: dict[int, tuple[Skill, SkillVersion]] = {}
    for skill, version in rows:
        latest.setdefault(skill.id, (skill, version))
    names: set[str] = set()
    loaded: list[LoadedSkill] = []
    for skill, version in latest.values():
        # The catalog is keyed by name, so two skills called alike would share one entry.
        name = skill.name if skill.name not in names else f"{skill.name} ({skill.id})"
        names.add(name)
        loaded.append(LoadedSkill(skill.id, version.version, SkillDoc(name, version.content, skill.description)))
    return loaded


async def _servers(db: AsyncSession, project_id: int) -> tuple[list[McpServerSpec], list[SkippedServer], list[str]]:
    result = await db.scalars(
        select(MCPServer)
        .join(MCPBinding, MCPBinding.server_id == MCPServer.id)
        .where(MCPBinding.project_id == project_id, MCPServer.enabled.is_(True))
        .order_by(MCPServer.id)
    )
    specs: list[McpServerSpec] = []
    unreadable: list[SkippedServer] = []
    digests: list[str] = []
    for server in result:
        try:
            stored = json.loads(server.config_json)
            if not isinstance(stored, dict):
                raise ValueError("the stored configuration is not an object")
            config = reveal(stored, unseal(server.secrets_ciphertext))
        except ValueError:  # bad JSON, and CredentialError, are both ValueErrors
            unreadable.append(SkippedServer(server.name, UNREADABLE))
            digests.append(_digest(server.id, "unreadable", server.config_json, server.secrets_ciphertext))
            continue
        # The revealed config, not the stored text: the ciphertext differs after every write.
        digests.append(_digest(server.id, server.name, server.transport, server.endpoint, config))
        specs.append(McpServerSpec(server.name, server.transport, config))
    return specs, unreadable, digests


async def load_injection(db: AsyncSession, conversation: Conversation) -> Injection:
    """The skills and MCP servers to give the conversation's session, read now."""
    skills = await _skills(db, conversation)
    specs, unreadable, digests = await _servers(db, conversation.project_id)
    fingerprint = _digest(sorted([loaded.skill_id, loaded.version] for loaded in skills), sorted(digests))
    return Injection(tuple(skills), tuple(specs), tuple(unreadable), fingerprint)
