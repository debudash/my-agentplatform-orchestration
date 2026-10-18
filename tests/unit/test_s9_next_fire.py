"""S9 unit tests: next-fire calculation, catch-up arithmetic and plain-language descriptions."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from yuno.scheduler.timing import ScheduleExprError, describe, due_fires, next_fire, resolve_once

T0 = datetime(2026, 10, 18, 9, 0, 0, tzinfo=UTC)
LONDON = ZoneInfo("Europe/London")


def test_s9_ac1_interval_fires_every_n_seconds() -> None:
    assert next_fire("interval", "900", "UTC", T0) == T0 + timedelta(minutes=15)
    assert next_fire("interval", " 2 ", "UTC", T0) == T0 + timedelta(seconds=2)


def test_s9_ac1_cron_uses_the_schedule_timezone() -> None:
    nxt = next_fire("cron", "0 9 * * MON-FRI", "Europe/London", datetime(2026, 10, 16, 9, 0, tzinfo=UTC))
    assert nxt == datetime(2026, 10, 19, 9, 0, tzinfo=LONDON)  # Friday 10:00 BST -> Monday 09:00 BST
    assert nxt.tzinfo == UTC and nxt.hour == 8


def test_s9_ac1_cron_is_dst_safe() -> None:
    # 09:00 London is 09:00 UTC before the spring change and 08:00 UTC after it.
    after = datetime(2026, 3, 28, 9, 30, tzinfo=UTC)
    assert next_fire("cron", "0 9 * * *", "Europe/London", after) == datetime(2026, 3, 29, 8, 0, tzinfo=UTC)
    # 01:30 does not exist on the spring-forward day: fire once at 02:00 BST, never skip the day.
    assert next_fire("cron", "30 1 * * *", "Europe/London", datetime(2026, 3, 28, 12, tzinfo=UTC)) == \
        datetime(2026, 3, 29, 2, 0, tzinfo=LONDON)
    # 01:30 happens twice on the fall-back day: fire only once.
    first = next_fire("cron", "30 1 * * *", "Europe/London", datetime(2026, 10, 24, 12, tzinfo=UTC))
    second = next_fire("cron", "30 1 * * *", "Europe/London", first)
    assert first == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    assert second == datetime(2026, 10, 26, 1, 30, tzinfo=UTC)


def test_s9_ac1_once_after_delay_and_at_a_time() -> None:
    assert resolve_once("+30", "UTC", T0) == (T0 + timedelta(seconds=30)).isoformat()
    assert next_fire("once", "+30", "UTC", T0) == T0 + timedelta(seconds=30)
    local = "2026-10-19T09:00:00"  # naive: read in the schedule timezone
    assert next_fire("once", local, "Europe/London", T0) == datetime(2026, 10, 19, 8, 0, tzinfo=UTC)
    assert next_fire("once", local, "Europe/London", datetime(2026, 10, 20, tzinfo=UTC)) is None


@pytest.mark.parametrize(("kind", "expr", "tz"), [
    ("interval", "0", "UTC"), ("interval", "-5", "UTC"), ("interval", "soon", "UTC"),
    ("cron", "every day", "UTC"), ("cron", "61 * * * *", "UTC"), ("cron", "0 9 * * *", "Mars/Olympus"),
    ("once", "tomorrow", "UTC"), ("once", "+0", "UTC"), ("once", "+x", "UTC"),
])
def test_s9_ac4_invalid_expressions_are_rejected(kind: str, expr: str, tz: str) -> None:
    with pytest.raises(ScheduleExprError):
        next_fire(kind, expr, tz, T0)


def test_s9_ac3_due_fires_finds_the_latest_missed_fire() -> None:
    first = T0 - timedelta(minutes=10 * 15)  # ten 15-minute intervals ago
    latest, count = due_fires("interval", "900", "UTC", first, T0 + timedelta(seconds=5))
    assert latest == T0 and count == 11
    latest, count = due_fires("cron", "*/15 * * * *", "UTC", first, T0 + timedelta(seconds=5))
    assert latest == T0 and count == 11
    assert due_fires("interval", "900", "UTC", T0, T0 + timedelta(seconds=1)) == (T0, 1)
    assert due_fires("once", "+30", "UTC", T0, T0 + timedelta(days=3)) == (T0, 1)
    # A long outage on a minutely cron does not iterate forever.
    latest, count = due_fires("cron", "* * * * *", "UTC", T0 - timedelta(days=30), T0)
    assert latest == T0 and count >= 1000


def test_s9_ac4_descriptions_are_plain_language() -> None:
    assert describe("interval", "900", "UTC", T0) == "every 15 min"
    assert describe("interval", "2", "UTC", T0) == "every 2 s"
    assert describe("interval", "7200", "UTC", T0) == "every 2 h"
    assert describe("interval", "90", "UTC", T0) == "every 90 s"
    assert describe("once", "2026-10-19T09:00:00+01:00", "Europe/London", T0) ==         "once at 2026-10-19 09:00 (Europe/London)"


@pytest.mark.parametrize(("expr", "tz", "text"), [
    ("0 9 * * MON-FRI", "Europe/London", "weekdays at 09:00 (Europe/London)"),
    ("30 0 * * *", "UTC", "every day at 00:30"),
    ("*/15 * * * *", "UTC", "every 15 min"),
    ("5 * * * *", "UTC", "every hour at :05"),
    ("0 18 * * SAT,SUN", "UTC", "weekends at 18:00"),
    ("0 8 * * MON", "America/New_York", "Mondays at 08:00 (America/New_York)"),
    ("0 6 1 * *", "UTC", "monthly on day 1 at 06:00"),
    ("0 9 1-7 * MON", "Europe/London", "cron 0 9 1-7 * MON (Europe/London)"),  # too complex: shown as written
    ("0 */2 * * *", "UTC", "cron 0 */2 * * * (UTC)"),
])
def test_s9_ac4_cron_cadence_in_plain_language(expr: str, tz: str, text: str) -> None:
    assert describe("cron", expr, tz, T0) == text
