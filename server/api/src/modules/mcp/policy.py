"""Write access for personal and global MCP definitions."""

from .exceptions import GlobalMcpAdminOnlyError, NotAllowedToChangeMcpServerError


def require_binding_write(scope: str, is_superuser: bool) -> None:
    if scope == "global" and not is_superuser:
        raise GlobalMcpAdminOnlyError()


def require_definition_write(created_by: int, user_id: int, is_superuser: bool) -> None:
    """Raise unless the caller made the definition or is an administrator.

    Raises:
        NotAllowedToChangeMcpServerError: The caller is neither.
    """
    if not (is_superuser or created_by == user_id):
        raise NotAllowedToChangeMcpServerError()
