"""Skill errors."""

from ..common.exceptions import (
    PermissionDeniedError,
    ResourceExistsError,
    ResourceNotFoundError,
    ValidationError,
)


class SkillNotFoundError(ResourceNotFoundError):
    """No such skill, or one the caller may not know exists."""

    public_detail = "The requested skill was not found."


class SkillVersionNotFoundError(ResourceNotFoundError):
    """No such version of this skill."""

    public_detail = "The requested skill version was not found."


class SkillFileNotFoundError(ResourceNotFoundError):
    """No such file in this version."""

    public_detail = "The requested skill file was not found."


class SkillBindingNotFoundError(ResourceNotFoundError):
    """No such binding in a scope the caller may see."""

    public_detail = "The requested skill binding was not found."


class SkillNameTakenError(ResourceExistsError):
    """Another skill in the same scope already holds that name."""

    public_detail = "A skill with this name already exists in this scope."


class SkillVersionConflictError(ResourceExistsError):
    """A draft already exists, or two writes raced for the same version."""

    public_detail = "This skill already has a draft, or was changed at the same time."


class NotAllowedToChangeSkillError(PermissionDeniedError):
    """Only the skill's creator or an administrator may change or delete it."""

    public_detail = "Only the creator of this skill or an administrator may change it."


class GlobalSkillAdminOnlyError(PermissionDeniedError):
    """Only an administrator may put a skill in force for everybody."""

    public_detail = "Only an administrator may bind a skill globally."


class ScopedCredentialRefusedError(PermissionDeniedError):
    """A credential that carries a scope may read skills but not write them."""

    public_detail = "A credential that carries a scope cannot change skills."


class NoDraftError(ResourceNotFoundError):
    """There is no draft to edit or publish."""

    public_detail = "This skill has no draft."


class SkillTooLargeError(ValidationError):
    """A file or a version is past its size limit."""

    public_detail = "A skill file is limited to 1 MiB and a version to 10 MiB."


class InvalidSkillPathError(ValidationError):
    """A file path that could leave the skill's directory or is malformed."""

    public_detail = "That file path is not allowed."


class NotRollbackableError(ValidationError):
    """Only an archived version can be put back in force."""

    public_detail = "Only an archived version can be rolled back to."


class ProjectScopeNotOpenError(ValidationError):
    """Project bindings are not available yet."""

    public_detail = "Project scope is not available for skills."
