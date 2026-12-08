"""Executor policy and scoped provider and route resources."""

from datetime import UTC, datetime
from typing import Annotated

from crudauth import Principal
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy import select, update

from ...infrastructure.auth.deps import CurrentPrincipalDep, CurrentSuperUserDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.config.settings import settings
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import MAX_INTEGER_ID
from ..conversation.runtime import get_driver
from ..gateway.throttle import costly
from ..sandbox.profile_service import SandboxProfileService
from . import probe as sandbox_tests
from .adapters import ADAPTERS
from .models import ModelProvider, ModelRoute
from .routing import (
    adapter_for,
    check_owner,
    check_revision,
    choose,
    credential,
    fresh,
    lock,
    policy,
    provider_for,
    route_for,
    verified,
)
from .routing_schemas import (
    Activate,
    CatalogRead,
    EffectiveRead,
    ExecutorRead,
    PolicyChange,
    PolicyRead,
    Probe,
    ProviderCreate,
    ProviderRead,
    ProviderUpdate,
    RouteCreate,
    RouteList,
    RouteRead,
    RouteUpdate,
    Scope,
)
from .sealing import seal

router = APIRouter(prefix="/api", tags=["Model routing"])
ResourceId = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID)]


async def writer(principal: CurrentPrincipalDep):
    if carries_a_scope(principal):
        raise HTTPException(403, "This credential cannot manage model configuration.")
    return principal


Writer = Annotated[Principal, Depends(writer)]


def owner_for(scope, principal):
    if carries_a_scope(principal):
        raise HTTPException(403, "This credential cannot access model configuration.")
    owner = principal.user_id if scope == "personal" else None
    check_owner(owner, principal.user_id, principal.is_superuser)
    return owner


def show_provider(row):
    return {
        "id": row.id,
        "name": row.name,
        "protocol": row.protocol,
        "base_url": row.base_url,
        "scope": "personal" if row.owner_id else "global",
        "has_api_key": True,
        "revision": row.revision,
    }


def show_route(route, provider, active, executor_id):
    tested = verified(route, provider, route.tested_executor if provider.owner_id is None else executor_id)
    return {
        "id": route.id,
        "provider_id": provider.id,
        "model": route.model,
        "revision": route.revision,
        "verified": tested,
        "tested_at": route.tested_at if tested else None,
        "active": active == route.id,
        **({"tested_executor": route.tested_executor if tested else None} if provider.owner_id is None else {}),
    }


async def forget_active(db, owner, route_ids):
    current = await policy(db, owner)
    if current.active_route_id in route_ids:
        current.active_route_id = None
        current.revision += 1
        db.add(current)


async def require_inactive(db, owner, route_ids):
    if (await policy(db, owner)).active_route_id in route_ids:
        raise HTTPException(409, "Deactivate or replace the active model before changing its configuration.")


async def check_provider_protocol(db, owner, protocol):
    if protocol not in {a.protocol for a in ADAPTERS.values()}:
        raise HTTPException(422, "Unsupported protocol.")
    if owner is not None:
        adapter_for(protocol, (await policy(db, None)).executor_id)


def probe_adapter(provider, executor):
    if provider.owner_id is None and (executor not in ADAPTERS or ADAPTERS[executor].protocol != provider.protocol):
        for adapter in ADAPTERS.values():
            if adapter.protocol == provider.protocol:
                return adapter
    return adapter_for(provider.protocol, executor)


async def inventory(db: AsyncSessionDep, *, refresh: bool = False):
    profile = await SandboxProfileService().choose(db, None, settings.SANDBOX_IMAGE)
    specs = {name: adapter.install_spec() for name, adapter in ADAPTERS.items()}
    try:
        found = await get_driver().scan_adapters(profile.image, specs, refresh=refresh)
    except Exception as exc:
        raise HTTPException(503, "Could not inspect the configured sandbox image. Retry the scan.") from exc
    return [
        {"id": adapter.id, "name": adapter.name, "protocols": [adapter.protocol], **found[adapter.id]}
        for adapter in ADAPTERS.values()
    ]


@router.get("/executors", response_model=list[ExecutorRead])
async def executors(db: AsyncSessionDep, admin: CurrentSuperUserDep):
    return await inventory(db)


@router.post("/executors/rescan", response_model=list[ExecutorRead], dependencies=[Depends(costly)])
async def rescan_executors(db: AsyncSessionDep, admin: CurrentSuperUserDep):
    return await inventory(db, refresh=True)


@router.get("/execution-policy", response_model=PolicyRead)
async def execution_policy(db: AsyncSessionDep, admin: CurrentSuperUserDep):
    row = await policy(db, None)
    return {"executor_id": row.executor_id, "revision": row.revision, "active_route_id": row.active_route_id}


@router.put("/execution-policy", response_model=PolicyRead)
async def switch_policy(payload: PolicyChange, db: AsyncSessionDep, principal: Writer):
    check_owner(None, principal.user_id, principal.is_superuser)
    if payload.executor_id not in ADAPTERS:
        raise HTTPException(422, "Unknown executor.")
    await lock(db)
    row = await policy(db, None)
    check_revision(row.revision, payload.expected_revision)
    if payload.route_id is not None:
        candidate, provider = await route_for(db, payload.route_id, principal.user_id, True)
        if provider.owner_id is not None or not verified(candidate, provider, payload.executor_id) or not fresh(candidate):
            raise HTTPException(409, "Test a compatible platform model before switching executors.")
    elif row.active_route_id is not None and row.executor_id != payload.executor_id:
        raise HTTPException(409, "Select a tested replacement platform model before switching executors.")
    if row.executor_id != payload.executor_id or payload.route_id is not None:
        row.executor_id = payload.executor_id
        row.active_route_id = payload.route_id
        row.revision += 1
        db.add(row)
    await db.commit()
    return {"executor_id": row.executor_id, "revision": row.revision, "active_route_id": row.active_route_id}


@router.get("/model-providers", response_model=list[ProviderRead])
async def providers(db: AsyncSessionDep, principal: CurrentPrincipalDep, scope: Scope = "personal"):
    owner = owner_for(scope, principal)
    rows = await db.scalars(
        select(ModelProvider)
        .where(ModelProvider.owner_id == owner, ModelProvider.revoked.is_(False))
        .order_by(ModelProvider.id)
    )
    return [show_provider(row) for row in rows]


@router.post("/model-providers", status_code=201, response_model=ProviderRead)
async def create_provider(payload: ProviderCreate, db: AsyncSessionDep, principal: Writer):
    owner = owner_for(payload.scope, principal)
    await lock(db)
    await check_provider_protocol(db, owner, payload.protocol)
    row = ModelProvider(
        owner_id=owner,
        name=payload.name,
        protocol=payload.protocol,
        base_url=payload.base_url,
        api_key_ciphertext=seal(settings.SECRET_KEY, payload.api_key.get_secret_value()),
    )
    db.add(row)
    await db.commit()
    return show_provider(row)


@router.get("/model-providers/{provider_id}", response_model=ProviderRead)
async def read_provider(provider_id: ResourceId, db: AsyncSessionDep, principal: Writer):
    return show_provider(await provider_for(db, provider_id, principal.user_id, principal.is_superuser))


@router.put("/model-providers/{provider_id}", response_model=ProviderRead)
async def update_provider(provider_id: ResourceId, payload: ProviderUpdate, db: AsyncSessionDep, principal: Writer):
    await lock(db)
    row = await provider_for(db, provider_id, principal.user_id, principal.is_superuser)
    check_revision(row.revision, payload.expected_revision)
    if payload.protocol != row.protocol or payload.api_key is not None:
        await check_provider_protocol(db, row.owner_id, payload.protocol)
    if payload.api_key is None and (payload.base_url != row.base_url or payload.protocol != row.protocol):
        raise HTTPException(422, "Enter the credential for the new endpoint.")
    if payload.api_key is not None:
        ids = await db.scalars(select(ModelRoute.id).where(ModelRoute.provider_id == row.id))
        await require_inactive(db, row.owner_id, set(ids))
    row.name, row.protocol, row.base_url = payload.name, payload.protocol, payload.base_url
    row.revision += 1
    if payload.api_key is not None:
        row.credential_revision = row.revision
        row.api_key_ciphertext = seal(settings.SECRET_KEY, payload.api_key.get_secret_value())
        await db.execute(
            update(ModelRoute)
            .where(ModelRoute.provider_id == row.id, ModelRoute.revoked.is_(False))
            .values(revision=ModelRoute.revision + 1, tested_at=None, tested_effort=None)
        )
    await db.commit()
    return show_provider(row)


@router.delete("/model-providers/{provider_id}", status_code=204)
async def delete_provider(
    provider_id: ResourceId,
    db: AsyncSessionDep,
    principal: Writer,
    expected_revision: Annotated[int, Query(ge=1, le=MAX_INTEGER_ID)],
):
    await lock(db)
    row = await provider_for(db, provider_id, principal.user_id, principal.is_superuser)
    check_revision(row.revision, expected_revision)
    ids = await db.scalars(select(ModelRoute.id).where(ModelRoute.provider_id == row.id))
    await require_inactive(db, row.owner_id, set(ids))
    row.revoked = True
    row.api_key_ciphertext = ""
    row.revision += 1
    await db.commit()
    return Response(status_code=204)


@router.post("/model-providers/{provider_id}/catalog", response_model=CatalogRead, dependencies=[Depends(costly)])
async def provider_catalog(provider_id: ResourceId, db: AsyncSessionDep, principal: Writer):
    row = await provider_for(db, provider_id, principal.user_id, principal.is_superuser)
    protocol = row.protocol
    cred = credential(row, None, settings.SECRET_KEY)
    await db.rollback()
    return {"models": await sandbox_tests.catalog(db, protocol, cred)}


@router.get("/model-routes/effective", response_model=EffectiveRead, response_model_exclude_unset=True)
async def effective_route(db: AsyncSessionDep, principal: CurrentPrincipalDep):
    selected = await choose(db, principal.user_id)
    if selected is None:
        return {"source": "none", "model": None}
    return {
        "source": "global" if selected.provider.owner_id is None else "personal",
        "model": selected.route.model,
        **({"effort": selected.route.tested_effort} if selected.route.tested_effort is not None else {}),
    }


@router.get("/model-routes", response_model=RouteList, response_model_exclude_unset=True)
async def routes(db: AsyncSessionDep, principal: CurrentPrincipalDep, scope: Scope = "personal"):
    owner = owner_for(scope, principal)
    current = await policy(db, owner)
    shared = await policy(db, None)
    rows = await db.execute(
        select(ModelRoute, ModelProvider)
        .join(ModelProvider)
        .where(ModelProvider.owner_id == owner, ModelProvider.revoked.is_(False), ModelRoute.revoked.is_(False))
        .order_by(ModelRoute.id)
    )
    return {
        "items": [show_route(route, provider, current.active_route_id, shared.executor_id) for route, provider in rows],
        "policy_revision": current.revision,
        "protocols": sorted({a.protocol for a in ADAPTERS.values() if owner is None or a.id == shared.executor_id}),
    }


@router.post("/model-routes", status_code=201, response_model=RouteRead, response_model_exclude_unset=True)
async def create_route(payload: RouteCreate, db: AsyncSessionDep, principal: Writer):
    await lock(db)
    provider = await provider_for(db, payload.provider_id, principal.user_id, principal.is_superuser)
    await check_provider_protocol(db, provider.owner_id, provider.protocol)
    row = ModelRoute(provider_id=provider.id, model=payload.model)
    db.add(row)
    await db.commit()
    return show_route(row, provider, None, None)


@router.get("/model-routes/{route_id}", response_model=RouteRead, response_model_exclude_unset=True)
async def read_route(route_id: ResourceId, db: AsyncSessionDep, principal: Writer):
    row, provider = await route_for(db, route_id, principal.user_id, principal.is_superuser)
    owner_policy = await policy(db, provider.owner_id)
    return show_route(row, provider, owner_policy.active_route_id, (await policy(db, None)).executor_id)


@router.put("/model-routes/{route_id}", response_model=RouteRead, response_model_exclude_unset=True)
async def update_route(route_id: ResourceId, payload: RouteUpdate, db: AsyncSessionDep, principal: Writer):
    await lock(db)
    row, provider = await route_for(db, route_id, principal.user_id, principal.is_superuser)
    check_revision(row.revision, payload.expected_revision)
    await require_inactive(db, provider.owner_id, {row.id})
    row.model = payload.model
    row.revision += 1
    row.tested_at = None
    row.tested_effort = None
    await db.commit()
    return show_route(row, provider, None, None)


@router.delete("/model-routes/{route_id}", status_code=204)
async def delete_route(
    route_id: ResourceId,
    db: AsyncSessionDep,
    principal: Writer,
    expected_revision: Annotated[int, Query(ge=1, le=MAX_INTEGER_ID)],
):
    await lock(db)
    row, provider = await route_for(db, route_id, principal.user_id, principal.is_superuser)
    check_revision(row.revision, expected_revision)
    await require_inactive(db, provider.owner_id, {row.id})
    row.revoked = True
    row.revision += 1
    await db.commit()
    return Response(status_code=204)


@router.post(
    "/model-routes/{route_id}/probe",
    response_model=RouteRead,
    response_model_exclude_unset=True,
    dependencies=[Depends(costly)],
)
async def probe_route(route_id: ResourceId, payload: Probe, db: AsyncSessionDep, principal: Writer):
    row, provider = await route_for(db, route_id, principal.user_id, principal.is_superuser)
    check_revision(row.revision, payload.expected_revision)
    if payload.executor_id is not None:
        if provider.owner_id is not None or not principal.is_superuser:
            raise HTTPException(403, "Only platform probes can select an executor.")
        adapter = adapter_for(provider.protocol, payload.executor_id)
    else:
        adapter = probe_adapter(provider, (await policy(db, None)).executor_id)
    current = await policy(db, provider.owner_id)
    if current.active_route_id == row.id and row.tested_executor != adapter.id:
        raise HTTPException(409, "Create a separate candidate route to test another executor.")
    version = provider.credential_revision
    cred = credential(provider, row.model, settings.SECRET_KEY)
    await db.rollback()
    effort = await sandbox_tests.probe(db, adapter, cred)
    await lock(db)
    row, provider = await route_for(db, route_id, principal.user_id, principal.is_superuser)
    check_revision(row.revision, payload.expected_revision)
    check_revision(provider.credential_revision, version)
    if provider.owner_id is not None and (await policy(db, None)).executor_id != adapter.id:
        raise HTTPException(409, "The execution policy changed during the test.")
    active = (await policy(db, provider.owner_id)).active_route_id
    if active == row.id and row.tested_executor != adapter.id:
        raise HTTPException(409, "The route was activated with another executor during the test.")
    row.tested_at = datetime.now(UTC)
    row.tested_provider_revision = version
    row.tested_executor = adapter.id
    row.tested_effort = effort
    await db.commit()
    return show_route(row, provider, active, adapter.id)


@router.post("/model-routes/{route_id}/activate", response_model=RouteRead, response_model_exclude_unset=True)
async def activate_route(route_id: ResourceId, payload: Activate, db: AsyncSessionDep, principal: Writer):
    await lock(db)
    route, provider = await route_for(db, route_id, principal.user_id, principal.is_superuser)
    check_revision(route.revision, payload.expected_revision)
    current = await policy(db, provider.owner_id)
    check_revision(current.revision, payload.expected_policy_revision)
    executor = (await policy(db, None)).executor_id
    if not verified(route, provider, executor) or not fresh(route):
        raise HTTPException(409, "Test this model with the current configuration before activating it.")
    current.active_route_id = route.id
    current.revision += 1
    db.add(current)
    await db.commit()
    return show_route(route, provider, route.id, executor)


@router.post("/model-routes/{route_id}/deactivate", status_code=204)
async def deactivate_route(route_id: ResourceId, payload: Activate, db: AsyncSessionDep, principal: Writer):
    await lock(db)
    route, provider = await route_for(db, route_id, principal.user_id, principal.is_superuser)
    check_revision(route.revision, payload.expected_revision)
    current = await policy(db, provider.owner_id)
    check_revision(current.revision, payload.expected_policy_revision)
    await forget_active(db, provider.owner_id, {route_id})
    await db.commit()
    return Response(status_code=204)
