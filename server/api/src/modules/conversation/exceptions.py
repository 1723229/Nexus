"""Conversation errors.

A conversation the caller may not see answers the same as one that does not exist.
"""

from ..common.exceptions import (
    PermissionDeniedError,
    ResourceExhaustedError,
    ResourceExistsError,
    ResourceNotFoundError,
    ServiceUnavailableError,
    ValidationError,
)


class ConversationNotFoundError(ResourceNotFoundError):
    """No such conversation, or one the caller may not know exists."""

    public_detail = "The requested conversation was not found."


class ReadOnlyConversationError(PermissionDeniedError):
    """The caller may read the conversation but not change it."""

    public_detail = "You can read this conversation but not change it."


class NotAllowedToDeleteError(PermissionDeniedError):
    """The caller may change the conversation, but only its creator or a project maintainer may delete it."""

    public_detail = "Only the creator or a project maintainer can delete this conversation."


class ConversationIdTakenError(ResourceExistsError):
    """The id the caller chose for a new conversation is already in use."""

    public_detail = "A conversation with this id already exists."


class ProjectMemoryMountConflictError(ResourceExistsError):
    public_detail = "The destination mount point .nexus/memory must be an empty directory."


class NoModelCredentialError(ValidationError):
    """Neither the caller nor the administrator has given the adapter a key to run with."""

    public_detail = "No model credentials are set for this agent. Add your own, or ask an administrator to set a default."


class SandboxLimitReachedError(ResourceExhaustedError):
    """The caller, or the host, already runs as many sandboxes as it may, and none can be reclaimed."""

    public_detail = "You have reached the limit of running conversations. Try again once one has stopped."
    retry_after = 30


class SandboxStartFailedError(ServiceUnavailableError):
    """The container did not come up, or its engine did not answer in time."""

    public_detail = "The conversation's sandbox did not start. Please try again."
    retry_after = 5


class SandboxDataMissingError(ServiceUnavailableError):
    public_detail = "The original sandbox image reference, conversation data, or required mount is missing."


class SandboxImageUnavailableError(ServiceUnavailableError):
    public_detail = "The original sandbox image is unavailable on this host. Restore the image and retry."


class PersonalCredentialsUnreadableError(ValidationError):
    """The caller's saved model key cannot be opened, which happens when the platform's secret key was changed."""

    public_detail = (
        "Your saved model key can no longer be opened, because the platform's secret key changed. "
        "Remove it in Settings and enter it again."
    )


class PlatformCredentialsUnreadableError(ServiceUnavailableError):
    """The administrator's default model key cannot be opened, which happens when the secret key was changed."""

    public_detail = (
        "The platform's default model key can no longer be opened, because the secret key changed. "
        "An administrator needs to enter it again."
    )
