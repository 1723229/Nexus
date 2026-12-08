"""Project errors.

Each names the status its base class maps to: not-found answers 404, exists answers 409,
permission answers 403.
"""

from ..common.exceptions import PermissionDeniedError, ResourceExistsError, ResourceNotFoundError


class ProjectNotFoundError(ResourceNotFoundError):
    """The caller has no access to this project."""

    public_detail = "The requested project was not found."


class ProjectNameTakenError(ResourceExistsError):
    """Another live project already holds that name."""

    public_detail = "A project with this name already exists."


class ProjectHasConversationsError(ResourceExistsError):
    public_detail = "Move or delete the project's conversations before deleting the project."


class NotAProjectMaintainerError(PermissionDeniedError):
    """The caller is in the project, but not high enough to do this."""

    public_detail = "Only a project maintainer may do this."


class NotAProjectOwnerError(PermissionDeniedError):
    public_detail = "Only the project owner may manage members."


class AlreadyAProjectMemberError(ResourceExistsError):
    """A member is added twice."""

    public_detail = "That account is already a member of this project."


class MemberNotFoundError(ResourceNotFoundError):
    """No such account in this project."""

    public_detail = "That account is not a member of this project."


class ProjectOwnerRequiredError(ResourceExistsError):
    public_detail = "The project owner must stay a maintainer."


class ProjectMembersChangedError(ResourceExistsError):
    public_detail = "The project members have changed. Reload the member list and try again."


class MemoryFileNotFoundError(ResourceNotFoundError):
    """No such file in the project's memory, or a name that cannot be one."""

    public_detail = "The requested memory file was not found."


class AccountNotFoundError(ResourceNotFoundError):
    """The supplied username or ID does not identify a live account."""

    public_detail = "No active account matches that user."
