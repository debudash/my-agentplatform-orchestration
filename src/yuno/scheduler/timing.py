"""Pure fire-time arithmetic for schedules: next fire, missed fires, and a plain-language description.

Every datetime in and out is timezone-aware; results are in UTC. Cron runs in the schedule's timezone.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cronsim import CronSim, CronSimError

MAX_COUNTED_FIRES = 1000


class ScheduleExprError(ValueError):
    """A schedule's expression or timezone does not parse."""


def zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ScheduleExprError(f"unknown timezone {tz!r}") from exc


def interval_seconds(expr: str) -> int:
    try:
        seconds = int(expr.strip())
    except ValueError as exc:
        raise ScheduleExprError(f"interval must be a whole number of seconds, got {expr!r}") from exc
    if seconds < 1:
        raise ScheduleExprError("interval must be at least 1 second")
    return seconds


def _cron(expr: str, start: datetime, tz: ZoneInfo, reverse: bool = False) -> CronSim:
    try:
        return CronSim(expr, start.astimezone(tz), reverse=reverse)
    except CronSimError as exc:
        raise ScheduleExprError(f"invalid cron expression {expr!r}: {exc}") from exc


def _once_at(expr: str, tz: ZoneInfo, after: datetime) -> datetime:
    """`+<seconds>` is a delay from `after`; anything else is an ISO datetime (naive = schedule timezone)."""
    text = expr.strip()
    if text.startswith("+"):
        try:
            delay = int(text[1:])
        except ValueError as exc:
            raise ScheduleExprError(f"delay must be '+<seconds>', got {expr!r}") from exc
        if delay < 1:
            raise ScheduleExprError("delay must be at least 1 second")
        return after + timedelta(seconds=delay)
    try:
        at = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ScheduleExprError(f"once needs an ISO datetime or '+<seconds>', got {expr!r}") from exc
    return at.replace(tzinfo=tz) if at.tzinfo is None else at


def next_fire(kind: str, expr: str, tz: str, after: datetime) -> datetime | None:
    """The first fire time strictly after `after`, or None when a one-off schedule has nothing left."""
    zi = zone(tz)
    match kind:
        case "interval":
            return (after + timedelta(seconds=interval_seconds(expr))).astimezone(UTC)
        case "cron":
            return next(_cron(expr, after, zi)).astimezone(UTC)
        case "once":
            at = _once_at(expr, zi, after)
            return at.astimezone(UTC) if at > after else None
    raise ScheduleExprError(f"unknown schedule kind {kind!r}")


def resolve_once(expr: str, tz: str, now: datetime) -> str:
    """Pin a one-off schedule to an absolute time when it is saved, so a delay counts from creation."""
    return _once_at(expr, zone(tz), now).isoformat()


def due_fires(kind: str, expr: str, tz: str, first: datetime, now: datetime) -> tuple[datetime, int]:
    """The most recent fire time in [first, now], where `first` is the stored due fire, and how many fires
    that range holds (counted up to MAX_COUNTED_FIRES)."""
    if kind == "interval":
        step = interval_seconds(expr)
        missed = int((now - first).total_seconds() // step)
        return first + timedelta(seconds=missed * step), missed + 1
    if kind != "cron":
        return first, 1
    latest, count = first, 1
    while count < MAX_COUNTED_FIRES:
        nxt = next_fire(kind, expr, tz, latest)
        if nxt is None or nxt > now:
            return latest, count
        latest, count = nxt, count + 1
    # A long outage: jump straight to the latest fire at or before now (cronsim's reverse is exclusive).
    edge = now.replace(microsecond=0) + timedelta(seconds=1)
    return next(_cron(expr, edge, zone(tz), reverse=True)).astimezone(UTC), count


def _duration(seconds: int) -> str:
    for unit, size in (("day", 86400), ("h", 3600), ("min", 60)):
        if seconds % size == 0:
            n = seconds // size
            return f"{n} {unit}{'s' if unit == 'day' and n > 1 else ''}"
    return f"{seconds} s"


def describe(kind: str, expr: str, tz: str) -> str:
    """A plain-language summary, e.g. 'every 15 min' or 'cron 0 9 * * MON-FRI (Europe/London)'."""
    match kind:
        case "interval":
            return f"every {_duration(interval_seconds(expr))}"
        case "cron":
            return f"cron {expr.strip()} ({tz})"
        case "once":
            text = expr.strip()
            if text.startswith("+"):
                return f"once after {_duration(int(text[1:]))}"
            at = _once_at(text, zone(tz), datetime.now(UTC)).astimezone(zone(tz))
            return f"once at {at:%Y-%m-%d %H:%M} ({tz})"
    return kind
