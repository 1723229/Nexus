"""Model endpoint errors."""

from ..common.exceptions import ResourceExistsError, ResourceNotFoundError


class ModelEndpointNotFoundError(ResourceNotFoundError):
    """No such model endpoint."""

    public_detail = "The requested model endpoint was not found."


class ModelEndpointNameTakenError(ResourceExistsError):
    """Another model endpoint already holds that name."""

    public_detail = "A model endpoint with this name already exists."
