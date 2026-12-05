"""The administrator's model endpoints: the default address and key each adapter runs on.

Only a superuser may read or write them. A response never carries a key, only its mask.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Response, status

from ...infrastructure.auth.deps import CurrentPrincipalDep, CurrentSuperUserDep
from ...infrastructure.config.settings import settings
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import MAX_INTEGER_ID
from .personal import user_dir
from .schemas import ModelEndpointCreate, ModelEndpointRead, ModelEndpointUpdate
from .service import ModelEndpointService
from .status import AdapterStatus, status_for

EndpointIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="Model endpoint ID")]

router = APIRouter(prefix="/api/model-endpoints", tags=["Model endpoints"])
service = ModelEndpointService()


@router.get(
    "/status",
    response_model=list[AdapterStatus],
    summary="Which model credential your next conversation would run on",
)
async def model_status(db: AsyncSessionDep, principal: CurrentPrincipalDep) -> list[AdapterStatus]:
    """For each adapter: your own key, the platform's default or none; never a key itself."""
    directory = user_dir(settings.SANDBOX_DATA_DIR, principal.user_id)

    return await status_for(db, directory, principal.user_id, settings.SECRET_KEY)


@router.get("", response_model=list[ModelEndpointRead], summary="List the model endpoints")
async def list_model_endpoints(db: AsyncSessionDep, admin: CurrentSuperUserDep) -> list[ModelEndpointRead]:
    return await service.list_all(db, settings.SECRET_KEY)


@router.post(
    "",
    response_model=ModelEndpointRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a model endpoint",
    responses={409: {"description": "Another endpoint holds that name"}},
)
async def create_model_endpoint(
    payload: ModelEndpointCreate, db: AsyncSessionDep, admin: CurrentSuperUserDep
) -> ModelEndpointRead:
    return await service.create(payload, admin["id"], db, settings.SECRET_KEY)


@router.patch(
    "/{endpoint_id}",
    response_model=ModelEndpointRead,
    summary="Change a model endpoint",
    responses={404: {"description": "No such endpoint"}, 409: {"description": "Another endpoint holds that name"}},
)
async def update_model_endpoint(
    endpoint_id: EndpointIdDep, payload: ModelEndpointUpdate, db: AsyncSessionDep, admin: CurrentSuperUserDep
) -> ModelEndpointRead:
    return await service.change(endpoint_id, payload, db, settings.SECRET_KEY)


@router.delete(
    "/{endpoint_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a model endpoint",
    responses={404: {"description": "No such endpoint"}},
)
async def delete_model_endpoint(endpoint_id: EndpointIdDep, db: AsyncSessionDep, admin: CurrentSuperUserDep) -> Response:
    await service.remove(endpoint_id, db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
