"""Reading and writing the administrator's model endpoints.

A write that moves the default commits once: the old default of the adapter is cleared in the same
transaction, so the one-default-per-adapter index is never broken between the two.
"""

from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .exceptions import ModelEndpointNameTakenError, ModelEndpointNotFoundError
from .models import ModelEndpoint
from .schemas import ModelEndpointCreate, ModelEndpointRead, ModelEndpointUpdate
from .sealing import MASK, InvalidToken, mask, seal, unseal

WRITE_LOCK = 7_265_002
"""The advisory lock every endpoint write takes, so two writes never race the one-default rule."""


def _read(row: ModelEndpoint, master: str) -> ModelEndpointRead:
    try:
        shown = mask(unseal(master, row.api_key_ciphertext))
    except InvalidToken:
        shown = MASK

    return ModelEndpointRead(
        id=row.id,
        agent_kind=row.agent_kind,
        name=row.name,
        base_url=row.base_url,
        api_key_masked=shown,
        default_model=row.default_model,
        models=list(row.models),
        enabled=row.enabled,
        is_default=row.is_default,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class ModelEndpointService:
    """Everything an administrator can do to a model endpoint."""

    async def _lock(self, db: AsyncSession) -> None:
        await db.execute(select(func.pg_advisory_xact_lock(WRITE_LOCK)))

    async def _commit(self, db: AsyncSession) -> None:
        """Commit; the name is the one other unique value, so a collision here is a taken name."""
        try:
            await db.commit()
        except IntegrityError as collision:
            await db.rollback()
            raise ModelEndpointNameTakenError() from collision

    async def _row(self, db: AsyncSession, endpoint_id: int) -> ModelEndpoint:
        row = await db.get(ModelEndpoint, endpoint_id)
        if row is None:
            raise ModelEndpointNotFoundError()

        return row

    async def _name_taken(self, db: AsyncSession, name: str, besides: int | None = None) -> bool:
        query = select(ModelEndpoint.id).where(ModelEndpoint.name == name)
        if besides is not None:
            query = query.where(ModelEndpoint.id != besides)

        return (await db.execute(query.limit(1))).scalar_one_or_none() is not None

    async def _clear_default(self, db: AsyncSession, agent_kind: str, besides: int | None = None) -> None:
        statement = update(ModelEndpoint).where(ModelEndpoint.agent_kind == agent_kind, ModelEndpoint.is_default.is_(True))
        if besides is not None:
            statement = statement.where(ModelEndpoint.id != besides)

        await db.execute(statement.values(is_default=False))

    async def list_all(self, db: AsyncSession, master: str) -> list[ModelEndpointRead]:
        found = await db.execute(select(ModelEndpoint).order_by(ModelEndpoint.id))

        return [_read(row, master) for row in found.scalars()]

    async def create(self, payload: ModelEndpointCreate, created_by: int, db: AsyncSession, master: str) -> ModelEndpointRead:
        await self._lock(db)
        if await self._name_taken(db, payload.name):
            await db.rollback()
            raise ModelEndpointNameTakenError()

        if payload.is_default:
            await self._clear_default(db, payload.agent_kind)

        row = ModelEndpoint(
            agent_kind=payload.agent_kind,
            name=payload.name,
            base_url=payload.base_url,
            api_key_ciphertext=seal(master, payload.api_key),
            created_by=created_by,
            default_model=payload.default_model,
            models=list(payload.models),
            enabled=payload.enabled,
            is_default=payload.is_default,
        )
        db.add(row)
        await self._commit(db)
        await db.refresh(row)

        return _read(row, master)

    async def change(self, endpoint_id: int, payload: ModelEndpointUpdate, db: AsyncSession, master: str) -> ModelEndpointRead:
        await self._lock(db)
        row = await self._row(db, endpoint_id)
        sent = payload.model_fields_set
        if not sent:
            return _read(row, master)

        if payload.name is not None and payload.name != row.name:
            if await self._name_taken(db, payload.name, besides=row.id):
                await db.rollback()
                raise ModelEndpointNameTakenError()
            row.name = payload.name
        if payload.base_url is not None:
            row.base_url = payload.base_url
        if payload.api_key is not None and not payload.api_key.startswith(MASK):
            row.api_key_ciphertext = seal(master, payload.api_key)
        if "default_model" in sent:
            row.default_model = payload.default_model
        if payload.models is not None:
            row.models = list(payload.models)
        if payload.enabled is not None:
            row.enabled = payload.enabled
        if payload.is_default is True:
            await self._clear_default(db, row.agent_kind, besides=row.id)
            row.is_default = True
        elif payload.is_default is False:
            row.is_default = False

        row.updated_at = datetime.now(UTC)
        await self._commit(db)
        await db.refresh(row)

        return _read(row, master)

    async def remove(self, endpoint_id: int, db: AsyncSession) -> None:
        row = await self._row(db, endpoint_id)
        await db.delete(row)
        await db.commit()
