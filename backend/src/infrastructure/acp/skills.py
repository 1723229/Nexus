"""Skills exposed to an ACP agent as files, plus a catalog that points at them.

Ported from OpenHands software-agent-sdk (MIT), openhands-sdk/openhands/sdk/agent/acp_skills.py.
Changes: a plain SkillDoc in place of the SDK Skill model, a snapshot that replaces the previous one, and the
secret-name block that rides in the same first-prompt suffix.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SkillDoc:
    """One published skill version, as the agent reads it."""

    name: str
    content: str
    description: str | None = None


def _description(skill: SkillDoc) -> str:
    if skill.description:
        return skill.description
    return next((line.strip() for line in skill.content.splitlines() if line.strip()), skill.name)


def _directory_name(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-") or "skill"
    candidate, suffix = base, 2
    while candidate.lower() in taken:
        candidate, suffix = f"{base}-{suffix}", suffix + 1
    taken.add(candidate.lower())
    return candidate


def write_skill_files(root: Path, skills: Sequence[SkillDoc]) -> dict[str, Path]:
    """Replace ``root`` with one ``<dir>/SKILL.md`` per skill and return each skill path by name."""
    shutil.rmtree(root, ignore_errors=True)
    locations: dict[str, Path] = {}
    taken: set[str] = set()
    for skill in skills:
        skill_dir = root / _directory_name(skill.name, taken)
        skill_dir.mkdir(parents=True, exist_ok=True)
        path = skill_dir / "SKILL.md"
        name = json.dumps(skill.name, ensure_ascii=False)
        description = json.dumps(_description(skill)[:1000], ensure_ascii=False)
        path.write_text(f"---\nname: {name}\ndescription: {description}\n---\n\n{skill.content}\n", encoding="utf-8")
        locations[skill.name] = path
    return locations


def render_skill_catalog(skills: Sequence[SkillDoc], locations: dict[str, Path]) -> str:
    """The catalog the agent reads: name, description and the file to open, for every skill given."""
    entries = [
        "  <skill>\n"
        f"    <name>{escape(skill.name)}</name>\n"
        f"    <description>{escape(_description(skill)[:1024])}</description>\n"
        f"    <location>{escape(str(locations[skill.name]))}</location>\n"
        "  </skill>"
        for skill in skills
    ]
    return (
        "<SKILLS>\n"
        "The following skills are available. When one is relevant to the task, "
        "read its SKILL.md at the given location with your file-reading tool "
        "and follow its instructions.\n\n"
        "<available_skills>\n" + "\n".join(entries) + "\n</available_skills>\n"
        "</SKILLS>"
    )


def render_secret_names(names: Iterable[str]) -> str:
    """Advertise the environment variables the agent process has, by name only."""
    listed = sorted({name for name in names if name})
    if not listed:
        return ""
    items = "\n".join(f"  <secret>{escape(name)}</secret>" for name in listed)
    return (
        "<CUSTOM_SECRETS>\n"
        "These environment variables are set for you. Use them by name and never print their values.\n"
        + items
        + "\n</CUSTOM_SECRETS>"
    )


def render_prompt_suffix(skills: Sequence[SkillDoc], locations: dict[str, Path], secret_names: Iterable[str] = ()) -> str:
    """The block appended to the first prompt of a session; empty when there is nothing to say."""
    listed = [skill for skill in skills if skill.name in locations]
    blocks = [render_skill_catalog(listed, locations)] if listed else []
    secrets = render_secret_names(secret_names)
    if secrets:
        blocks.append(secrets)
    return "\n\n".join(blocks)
