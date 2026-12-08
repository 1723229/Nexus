"""Which cron tick a job last owed a run for, and whether that run has been made.

Pure functions of a cron text, a time zone and a clock reading, so the tests can hand them a ``now``.
Everything is answered in UTC; the expression is read in the job's own zone.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterBadDateError, CroniterBadTypeRangeError, CroniterError, croniter

PROBE_START = datetime(2026, 7, 1)
"""A fixed day to ask a new expression for its first fire time, so validation does not depend on today."""

MIN_INTERVAL_SECONDS = 60
"""The shortest gap two runs of one job may have; every conversation is a sandbox, so a faster job is refused."""

SAMPLE = 10


class InvalidScheduleError(ValueError):
    """The cron expression or the time zone is not usable; the message names which, never echoes it."""


class ScheduleExhausted(InvalidScheduleError):
    """A valid schedule has no further occurrence."""


def check_timezone(name: str) -> str:
    """The zone name, when it is one."""
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise InvalidScheduleError("The time zone is not a known one.") from error

    return name


def check_cron(expression: str) -> str:
    """The expression, when it is valid, can fire at all, and never fires faster than once a minute.

    Raises:
        InvalidScheduleError: It is not a cron expression, it can never fire (``0 0 31 2 *``), or it fires too often.
    """
    if not croniter.is_valid(expression):
        raise InvalidScheduleError("The cron expression is not valid.")

    fires = []
    try:
        walker = croniter(expression, PROBE_START)
        for _ in range(SAMPLE):
            fires.append(walker.get_next(datetime))
    except CroniterBadDateError as error:
        if not fires:
            raise InvalidScheduleError("The cron expression never fires.") from error
    except (CroniterError, CroniterBadTypeRangeError) as error:
        raise InvalidScheduleError("The cron expression is not valid.") from error

    gaps = [(later - earlier).total_seconds() for earlier, later in zip(fires, fires[1:], strict=False)]
    if gaps and min(gaps) < MIN_INTERVAL_SECONDS:
        raise InvalidScheduleError("The cron expression fires more than once a minute.")

    return expression


def previous_tick(expression: str, timezone: str, now: datetime) -> datetime:
    """The latest moment at or before ``now`` the expression fired, in UTC.

    Raises:
        InvalidScheduleError: The expression or the zone cannot be used.
    """
    try:
        zone = ZoneInfo(timezone)
        # get_prev is strictly earlier than its start, and a tick at exactly ``now`` is one that has come.
        local = (now + timedelta(microseconds=1)).astimezone(zone)
        fired: datetime = croniter(expression, local).get_prev(datetime)
    except (
        ZoneInfoNotFoundError,
        ValueError,
        OSError,
        CroniterError,
        CroniterBadDateError,
        CroniterBadTypeRangeError,
    ) as error:
        raise InvalidScheduleError("The schedule cannot be read.") from error

    return fired.astimezone(UTC)


def next_tick(expression: str, timezone: str, now: datetime) -> datetime:
    """The first moment after ``now`` the expression fires, in UTC."""
    try:
        zone = ZoneInfo(timezone)
        fired: datetime = croniter(expression, now.astimezone(zone)).get_next(datetime)
    except CroniterBadDateError as error:
        raise ScheduleExhausted("The schedule has no further occurrence.") from error
    except (ZoneInfoNotFoundError, ValueError, OSError, CroniterError, CroniterBadTypeRangeError) as error:
        raise InvalidScheduleError("The schedule cannot be read.") from error

    return fired.astimezone(UTC)


def tick_name(tick: datetime) -> str:
    """The name a run of this tick goes by: the tick as an ISO text in UTC, so a late or repeated poll names the same run."""
    return tick.astimezone(UTC).isoformat()


def due_tick(
    expression: str, timezone: str, now: datetime, *, last_triggered: datetime | None, created: datetime
) -> datetime | None:
    """The tick a job owes a run for, or ``None`` when it owes none.

    A job is due when its latest tick is after the last one it ran for; one never run counts from when it was
    made, so a new job does not run for a tick before it existed. After downtime only the latest tick is owed,
    once: the ticks missed in between are not made up.
    """
    tick = previous_tick(expression, timezone, now)
    since = last_triggered if last_triggered is not None else created

    return tick if tick > since else None
