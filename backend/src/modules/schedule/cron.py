"""Cron arithmetic for schedules: validation, and the fire times around an instant.

Ported from the automation project (openhands/automation/utils/cron.py).  Changed: no Automation type, no ``utcnow`` helper
(callers pass ``now``), and timezone handling written once in ``_local``.  Kept: a cron expression is accepted only when
croniter can compute a fire time from it, because ``croniter.is_valid`` also accepts ``0 0 31 2 *``, which never fires and
would sit in the scheduler's polling for good; and the due test compares the previous fire time with a reference instant
instead of matching the current minute, so a scheduler that was down still fires what it missed, once.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterBadDateError, CroniterBadTypeRangeError, CroniterError, croniter

_VALIDATION_BASE = datetime(2026, 7, 1)
_INTERVAL_SAMPLES = 10


def validate_timezone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise ValueError(f"Invalid timezone: {name}") from error
    return name


def validate_cron(expression: str) -> str:
    """The expression, if it is valid and can fire at all."""
    if not croniter.is_valid(expression):
        raise ValueError(f"Invalid cron expression: {expression}")
    try:
        croniter(expression, _VALIDATION_BASE).get_next(datetime)
    except CroniterBadDateError as error:
        raise ValueError(f"Cron expression cannot produce any fire time: {expression}") from error
    except (CroniterError, CroniterBadTypeRangeError) as error:
        raise ValueError(f"Invalid cron expression: {expression}") from error
    return expression


def min_interval_seconds(expression: str) -> float:
    """The shortest gap between consecutive fire times, sampled from a fixed base so the answer does not vary."""
    cron = croniter(expression, _VALIDATION_BASE)
    times = [cron.get_next(datetime) for _ in range(_INTERVAL_SAMPLES)]
    return float(min((later - earlier).total_seconds() for earlier, later in zip(times, times[1:], strict=False)))


def _aware(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def _fire(expression: str, timezone: str, base: datetime, *, forward: bool) -> datetime:
    zone = ZoneInfo(timezone)
    local = _aware(base).astimezone(zone).replace(tzinfo=None)
    cron = croniter(expression, local)
    found: datetime = cron.get_next(datetime) if forward else cron.get_prev(datetime)
    return found.replace(tzinfo=zone).astimezone(UTC)


def next_fire(expression: str, timezone: str, base: datetime) -> datetime:
    """The first fire time after ``base``, as an aware UTC instant."""
    return _fire(expression, timezone, base, forward=True)


def prev_fire(expression: str, timezone: str, base: datetime) -> datetime:
    """The last fire time before ``base`` (at it, when ``base`` is a fire time), as an aware UTC instant."""
    return _fire(expression, timezone, base, forward=False)


def is_due(expression: str, timezone: str, now: datetime, last_triggered_at: datetime | None, created_at: datetime) -> bool:
    """Whether a fire time has passed since the last trigger, or since creation for a schedule that never fired.

    The reference for a schedule that never fired is its creation, so a new schedule does not catch up on the past.
    """
    reference = _aware(last_triggered_at if last_triggered_at is not None else created_at)
    return prev_fire(expression, timezone, now) > reference
