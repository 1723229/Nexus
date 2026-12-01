"""Domain exception classes for business logic errors.

The status code comes from the closest base class in ``EXCEPTION_MAPPING``; a
feature chooses the client-facing message by setting ``public_detail`` on its own
subclass, so the mapping never has to name a feature's errors.
"""

from typing import ClassVar


class DomainError(Exception):
    """Base class for all domain-specific errors."""

    public_detail: ClassVar[str | None] = None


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


class StorageUnavailableError(DomainError):
    """Raised when the configured object store cannot complete an operation."""

    public_detail: ClassVar[str] = "File storage is temporarily unavailable."


class ExternalProviderError(DomainError):
    """Raised when a configured external provider cannot fulfill a request."""

    public_detail: ClassVar[str] = "The external provider could not fulfill the request."

    def __init__(self, provider: str, status_code: int, message: str, *, retry_after: str | None = None) -> None:
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code if 400 <= status_code <= 599 else 502
        self.retry_after = retry_after
