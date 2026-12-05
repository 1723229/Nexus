"""Domain exception classes for business logic errors.

The status code comes from the closest base class in ``EXCEPTION_MAPPING``; a
feature chooses the client-facing message by setting ``public_detail`` on its own
subclass, so the mapping never has to name a feature's errors.
"""

from typing import ClassVar


class DomainError(Exception):
    """Base class for all domain-specific errors."""

    public_detail: ClassVar[str | None] = None
    retry_after: ClassVar[int | None] = None
    """Seconds after which the same request may be sent again, when the error can say."""


class ResourceNotFoundError(DomainError):
    """Raised when a requested resource cannot be found."""

    pass


class ResourceExistsError(DomainError):
    """Raised when attempting to create a resource that already exists."""

    pass


class ValidationError(DomainError):
    """Raised when data validation fails."""

    pass


class PermissionDeniedError(DomainError):
    """Raised when a user attempts an action they don't have permission for."""

    pass


class PersistenceError(DomainError):
    """Raised when a write the caller is entitled to make doesn't come back from the database."""

    pass


class ResourceExhaustedError(DomainError):
    """Raised when a limit the caller has reached stops the request; it may be retried once something frees up."""

    pass


class ServiceUnavailableError(DomainError):
    """Raised when something the request depends on is not there right now; it may be retried shortly."""

    pass
