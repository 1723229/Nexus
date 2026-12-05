"""Which model credential an account's next conversation would run on, without opening anything to show it.

The model page reads this to say "your own key", "the platform's default" or "none yet", and which models the
default offers. Only names and addresses come out: never a key.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ModelEndpoint
from .personal import NAMES, SUBSCRIPTIONS, UnreadableSecretsError, model_from, personal_key, read_secrets
from .resolver import CLAUDE_CODE, CODEX, DEFAULT, PERSONAL

Source = Literal["personal", "default", "none"]


class AdapterStatus(BaseModel):
    """What one adapter would run on."""

    agent_kind: str
    source: Source
    base_url: str | None = None
    model: str | None = None
    models: list[str] = []
    subscription: bool = False
    unreadable: bool = False


async def status_for(db: AsyncSession, directory: Path, user_id: int, master: str) -> list[AdapterStatus]:
    """One entry per adapter, in a fixed order."""
    unreadable = False
    try:
        secrets = read_secrets(directory, personal_key(master, user_id))
    except UnreadableSecretsError:
        secrets, unreadable = {}, True

    found = await db.execute(select(ModelEndpoint).where(ModelEndpoint.is_default.is_(True), ModelEndpoint.enabled.is_(True)))
    defaults = {row.agent_kind: row for row in found.scalars().all()}

    report: list[AdapterStatus] = []
    for kind in (CLAUDE_CODE, CODEX):
        key_name, url_name = NAMES[kind]
        subscription = bool(secrets.get(SUBSCRIPTIONS[kind], "").strip())
        own = bool(secrets.get(key_name, "").strip()) or subscription
        chosen = model_from(directory, kind)
        row = defaults.get(kind)
        if own:
            report.append(
                AdapterStatus(
                    agent_kind=kind,
                    source=PERSONAL,
                    base_url=None if subscription else (secrets.get(url_name) or None),
                    model=chosen,
                    subscription=subscription,
                    unreadable=unreadable,
                )
            )
        elif row is not None:
            report.append(
                AdapterStatus(
                    agent_kind=kind,
                    source=DEFAULT,
                    base_url=row.base_url or None,
                    model=row.default_model or None,
                    models=[str(name) for name in (row.models or [])],
                    unreadable=unreadable,
                )
            )
        else:
            report.append(AdapterStatus(agent_kind=kind, source="none", unreadable=unreadable))

    return report
