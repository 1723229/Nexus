"""Who may put an MCP server in force where, and who may change a definition.

A global binding is for an administrator. A project binding follows the project's own rules: a
maintainer writes it and any member reads it. An account's own scope asks for nothing more than
being signed in. A definition is changed by its creator or an administrator.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from ..project import policy as project_policy
from ..project.exceptions import ProjectMembersOnlyError
from ..project.models import ProjectMemberRole
from .exceptions import GlobalMcpAdminOnlyError, NotAllowedToChangeMcpServerError


def _project(project_id: int | None) -> int:
    if project_id is None:
        raise ValueError("a project scope names a project")

    return project_id


async def require_binding_write(
    db: AsyncSession, scope: str, user_id: int, is_superuser: bool, project_id: int | None = None
) -> None:
    """Raise unless the caller may put a server in force, or take it out, in this scope.

    Raises:
        GlobalMcpAdminOnlyError: The scope is global and the caller is not an administrator.
        ProjectNotFoundError: The scope is a project the caller cannot see.
        NotAProjectMaintainerError: The scope is a project the caller sees but does not maintain.
    """
    if scope == "global":
        if not is_superuser:
            raise GlobalMcpAdminOnlyError()

        return

    if scope == "project":
        await project_policy.requiring(db, _project(project_id), user_id, ProjectMemberRole.MAINTAINER.value)


async def require_binding_read(db: AsyncSession, scope: str, user_id: int, project_id: int | None = None) -> None:
    """Raise unless the caller may see what is in force in this scope.

    A listed project is visible to everybody, but its servers carry commands and addresses, so they are
    shown to its members only.

    Raises:
        ProjectNotFoundError: The scope is a project the caller cannot see.
        ProjectMembersOnlyError: The caller sees the project but is not in it.
    """
    if scope != "project":
        return

    project_id = _project(project_id)
    await project_policy.reachable(db, project_id, user_id)
    if await project_policy.role_of(db, project_id, user_id) is None:
        raise ProjectMembersOnlyError()


def require_definition_write(created_by: int, user_id: int, is_superuser: bool) -> None:
    """Raise unless the caller made the definition or is an administrator.

    Raises:
        NotAllowedToChangeMcpServerError: The caller is neither.
    """
    if not (is_superuser or created_by == user_id):
        raise NotAllowedToChangeMcpServerError()
