"""What a client is told when a schedule request cannot go ahead because of the schedule's own state."""

from ..common.exceptions import ResourceExistsError


class ScheduleChanged(ResourceExistsError):
    """The edit was made from a copy of the schedule that has been changed since."""

    public_detail = "The schedule was changed since it was opened. Reload it and make the change again."


class RunNotStarted(ResourceExistsError):
    """A run asked for by hand ended before it had a conversation; its row says why."""

    public_detail = "The run could not be started. The schedule's last run says why."
