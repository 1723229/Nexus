"""Sandbox profile errors."""

from ..common.exceptions import PermissionDeniedError, ResourceExistsError, ResourceNotFoundError, ValidationError


class SandboxProfileNotFoundError(ResourceNotFoundError):
    """No such profile."""

    public_detail = "The requested sandbox profile was not found."


class SandboxProfileNameTakenError(ResourceExistsError):
    """Another profile already has this name."""

    public_detail = "A sandbox profile with this name already exists."


class SandboxProfileAdminOnlyError(PermissionDeniedError):
    """Writing a profile, building it or reading its Dockerfile is for platform administrators."""

    public_detail = "Only a platform administrator can manage sandbox profiles."


class ScopedCredentialCannotWriteSandboxProfileError(PermissionDeniedError):
    """A credential that carries a scope may not change what the sandboxes run."""

    public_detail = "A credential that carries a scope cannot manage sandbox profiles."


class InvalidDockerfileError(ValidationError):
    """The Dockerfile does not start from the platform's sandbox image."""

    public_detail = "The Dockerfile must start with FROM and the platform's sandbox base image."


class SandboxProfileNotReadyError(ValidationError):
    """A conversation asked for a profile whose image is not built."""

    public_detail = "That sandbox profile has no built image yet."


class SandboxProfileBuildingError(ResourceExistsError):
    """The profile is being built, or a change would race the build."""

    public_detail = "This sandbox profile is being built."


class SandboxProfileInUseError(ResourceExistsError):
    """Conversations were started from the profile."""

    public_detail = "Conversations were started from this sandbox profile, so it cannot be deleted."


class SandboxProfileNotBuiltError(ValidationError):
    """Only a built profile can be the default."""

    public_detail = "Build the profile before making it the default."
