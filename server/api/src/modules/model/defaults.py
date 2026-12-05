"""The administrator's default credential for an adapter, read from the table and opened.

Only an enabled row marked as the default is used. The key on the row is sealed under the master
key; a row that cannot be opened is an error rather than a missing default, so a wrong master key
is noticed instead of quietly sending every conversation to the "no credentials" answer.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ModelEndpoint
from .resolver import Credential
from .sealing import InvalidToken, unseal


class UnreadableEndpointError(Exception):
    """The default endpoint's key was not sealed under this master key, or was changed since."""


async def default_credential(db: AsyncSession, agent_kind: str, master: str) -> Credential | None:
    """The default credential of the adapter, or ``None`` when no enabled default is set.

    Raises:
        UnreadableEndpointError: The row exists but its key cannot be opened. The message names the
            endpoint, never the key.
    """
    found = await db.execute(
        select(ModelEndpoint).where(
            ModelEndpoint.agent_kind == agent_kind,
            ModelEndpoint.is_default.is_(True),
            ModelEndpoint.enabled.is_(True),
        )
    )
    row = found.scalar_one_or_none()
    if row is None:
        return None

    try:
        key = unseal(master, row.api_key_ciphertext)
    except InvalidToken as error:
        raise UnreadableEndpointError(
            f"the key of the default endpoint {row.name!r} cannot be opened with this master key"
        ) from error

    return Credential(api_key=key, base_url=row.base_url or None, model=row.default_model or None)
