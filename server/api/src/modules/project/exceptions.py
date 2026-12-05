"""Project errors.

Each names the status its base class maps to: not-found answers 404, exists answers 409,
permission answers 403.
"""

from ..common.exceptions import PermissionDeniedError, ResourceExistsError, ResourceNotFoundError


class ProjectNotFoundError(ResourceNotFoundError):
    """No such project, or one the caller may not know exists.

    A private project answers this rather than 403, so a name is not a way to learn that
    somebody else's project is there.
    """

    public_detail = "The requested project was not found."


class ProjectNameTakenError(ResourceExistsError):
    """Another live project already holds that name."""

    public_detail = "A project with this name already exists."


class ProjectHasConversationsError(ResourceExistsError):
    public_detail = "Move or delete the project's conversations before deleting the project."


class NotAProjectMaintainerError(PermissionDeniedError):
    """The caller is in the project, but not high enough to do this."""

    public_detail = "Only a project maintainer may do this."


class AlreadyAProjectMemberError(ResourceExistsError):
    """A member is added twice, or a member asks to join."""

    public_detail = "That account is already a member of this project."


class ProjectNotListedError(PermissionDeniedError):
    """Someone outside a private project asks to join it."""

    public_detail = "This project is private; a maintainer has to add you."


class MemberNotFoundError(ResourceNotFoundError):
    """No such account in this project."""

    public_detail = "That account is not a member of this project."


class LastMaintainerError(ResourceExistsError):
    """Removing this member, or lowering this role, would leave no maintainer."""

    public_detail = "A project needs at least one maintainer."


class JoinRequestNotFoundError(ResourceNotFoundError):
    """No such request in this project."""

    public_detail = "The requested join request was not found."


class JoinRequestAlreadyPendingError(ResourceExistsError):
    """One pending request per account per project."""

    public_detail = "A request to join this project is already pending."


class JoinRequestAlreadyAnsweredError(ResourceExistsError):
    """The request was approved, rejected or withdrawn already."""

    public_detail = "That request has already been answered."


class ProjectMembersOnlyError(PermissionDeniedError):
    """The caller can see a listed project but is not in it, and what is asked is for members."""

    public_detail = "Only members of this project may do this."


class MemoryFileNotFoundError(ResourceNotFoundError):
    """No such file in the project's memory, or a name that cannot be one."""

    public_detail = "The requested memory file was not found."


class AccountNotFoundError(ResourceNotFoundError):
    """The supplied username or ID does not identify a live account."""

    public_detail = "No active account matches that user."
