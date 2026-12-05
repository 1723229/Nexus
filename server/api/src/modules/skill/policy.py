"""Who may change a skill and put it in force where."""

from .exceptions import (
    GlobalSkillAdminOnlyError,
    NotAllowedToChangeSkillError,
    ProjectScopeNotOpenError,
    ScopedCredentialRefusedError,
)


def require_unscoped(carries_scope: bool) -> None:
    """Raise when the credential carries a scope: a scoped credential may read, never write.

    Raises:
        ScopedCredentialRefusedError: The credential carries a scope.
    """
    if carries_scope:
        raise ScopedCredentialRefusedError()


def require_binding_write(scope: str, is_superuser: bool) -> None:
    """Raise unless the caller may put a skill in force, or take it out, in this scope.

    Raises:
        ProjectScopeNotOpenError: The scope is a project; those are not open yet.
        GlobalSkillAdminOnlyError: The scope is global and the caller is not an administrator.
    """
    if scope == "project":
        raise ProjectScopeNotOpenError()
    if scope == "global" and not is_superuser:
        raise GlobalSkillAdminOnlyError()


def can_write_definition(created_by: int, user_id: int, is_superuser: bool) -> bool:
    return is_superuser or created_by == user_id


def require_definition_write(created_by: int, user_id: int, is_superuser: bool) -> None:
    """Raise unless the caller made the skill or is an administrator.

    Raises:
        NotAllowedToChangeSkillError: The caller is neither.
    """
    if not can_write_definition(created_by, user_id, is_superuser):
        raise NotAllowedToChangeSkillError()
