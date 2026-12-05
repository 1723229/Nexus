"""Which tick a job owes, read from fixed clock values."""

from datetime import UTC, datetime, timedelta

import pytest

from src.modules.schedule.cron import (
    InvalidScheduleError,
    check_cron,
    check_timezone,
    due_tick,
    next_tick,
    previous_tick,
    tick_name,
)


def at(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def test_a_valid_expression_and_zone_pass() -> None:
    assert check_cron("0 9 * * 1-5") == "0 9 * * 1-5"
    assert check_timezone("Asia/Shanghai") == "Asia/Shanghai"


@pytest.mark.parametrize("expression", ["", "not cron", "61 * * * *", "* * * *", "0 0 31 2 *", "* * * * * *"])
def test_an_expression_that_is_not_one_or_never_fires_is_refused(expression: str) -> None:
    with pytest.raises(InvalidScheduleError):
        check_cron(expression)


def test_a_schedule_faster_than_a_minute_is_refused() -> None:
    with pytest.raises(InvalidScheduleError):
        check_cron("* * * * * */30")


def test_the_error_does_not_echo_the_expression() -> None:
    with pytest.raises(InvalidScheduleError) as caught:
        check_cron("secret-looking text")

    assert "secret-looking" not in str(caught.value)


@pytest.mark.parametrize("zone", ["", "Mars/Olympus", "../etc/passwd"])
def test_an_unknown_zone_is_refused(zone: str) -> None:
    with pytest.raises(InvalidScheduleError):
        check_timezone(zone)


def test_the_previous_tick_is_the_latest_fire_at_or_before_now() -> None:
    assert previous_tick("0 9 * * *", "UTC", at(2026, 12, 3, 10, 30)) == at(2026, 12, 3, 9)
    assert previous_tick("0 9 * * *", "UTC", at(2026, 12, 3, 9, 0)) == at(2026, 12, 3, 9)
    assert previous_tick("0 9 * * *", "UTC", at(2026, 12, 3, 8, 59)) == at(2026, 12, 2, 9)


def test_the_expression_is_read_in_the_jobs_own_zone() -> None:
    # 09:00 in Shanghai (UTC+8) is 01:00 UTC.
    assert previous_tick("0 9 * * *", "Asia/Shanghai", at(2026, 12, 3, 3)) == at(2026, 12, 3, 1)


def test_new_york_spring_gap_fires_at_the_first_valid_minute() -> None:
    zone = "America/New_York"
    before = at(2026, 3, 8, 6, 59)
    tick = at(2026, 3, 8, 7)
    assert next_tick("30 2 * * *", zone, before) == tick
    assert previous_tick("30 2 * * *", zone, tick) == tick
    assert next_tick("30 2 * * *", zone, tick) == at(2026, 3, 9, 6, 30)


def test_both_new_york_fall_back_occurrences_have_distinct_run_times() -> None:
    zone = "America/New_York"
    first, second = at(2026, 11, 1, 5, 30), at(2026, 11, 1, 6, 30)
    assert next_tick("30 1 * * *", zone, first) == second
    for tick in (first, second):
        assert previous_tick("30 1 * * *", zone, tick) == tick
    assert tick_name(first) != tick_name(second)


def test_the_next_tick_is_after_now() -> None:
    assert next_tick("0 9 * * *", "UTC", at(2026, 12, 3, 9)) == at(2026, 12, 4, 9)


def test_the_tick_name_is_an_iso_text_in_utc() -> None:
    assert tick_name(at(2026, 12, 3, 9)) == "2026-12-03T09:00:00+00:00"
    shanghai = datetime(2026, 12, 3, 17, tzinfo=UTC).astimezone(UTC)
    assert tick_name(shanghai) == "2026-12-03T17:00:00+00:00"


def test_a_job_is_due_when_its_latest_tick_is_after_the_last_it_ran_for() -> None:
    created = at(2026, 12, 1)

    assert due_tick("0 9 * * *", "UTC", at(2026, 12, 3, 10), last_triggered=at(2026, 12, 2, 9), created=created) == at(
        2026, 12, 3, 9
    )
    assert due_tick("0 9 * * *", "UTC", at(2026, 12, 3, 10), last_triggered=at(2026, 12, 3, 9), created=created) is None


def test_a_job_never_run_counts_from_when_it_was_made_and_does_not_run_for_the_past() -> None:
    created = at(2026, 12, 3, 9, 30)

    assert due_tick("0 9 * * *", "UTC", at(2026, 12, 3, 10), last_triggered=None, created=created) is None
    assert due_tick("0 9 * * *", "UTC", at(2026, 12, 4, 9, 1), last_triggered=None, created=created) == at(2026, 12, 4, 9)


def test_after_downtime_only_the_latest_tick_is_owed_once() -> None:
    now = at(2026, 12, 10, 12)
    tick = due_tick("0 * * * *", "UTC", now, last_triggered=now - timedelta(days=5), created=now - timedelta(days=9))

    assert tick == at(2026, 12, 10, 12)
