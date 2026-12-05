"""Schedule errors."""

from ..common.exceptions import ResourceExhaustedError, ResourceExistsError, ResourceNotFoundError, ValidationError


class ScheduleJobNotFoundError(ResourceNotFoundError):
    """No such job, or one that belongs to somebody else; the two answer alike."""

    public_detail = "The requested scheduled task was not found."


class ScheduleNameTakenError(ResourceExistsError):
    """The caller already has a task by that name."""

    public_detail = "You already have a scheduled task with this name."


class ScheduleInvalidError(ValidationError):
    """The cron expression or the time zone cannot be used."""

    public_detail = "The cron expression or the time zone cannot be used, or it fires more than once a minute."


class ScheduleLimitReachedError(ResourceExhaustedError):
    """The caller already has as many scheduled tasks as one account may."""

    public_detail = "You have reached the number of scheduled tasks one account may have."


class ScheduleProjectAccessError(ValidationError):
    """A task cannot be put in a project the caller may not write in."""

    public_detail = "You cannot schedule tasks in that project."
