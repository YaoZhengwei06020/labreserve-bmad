"""Controllable Asia/Shanghai (+08:00) clock utilities (RULE-02, BR-03)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

SHANGHAI_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")

_fixed_now: datetime | None = None


def to_shanghai(dt: datetime) -> datetime:
    """Normalize any datetime into Asia/Shanghai (+08:00) timezone."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=SHANGHAI_TZ)
    return dt.astimezone(SHANGHAI_TZ)


def now() -> datetime:
    """Return current Beijing time, or the frozen test clock if configured."""
    if _fixed_now is not None:
        return _fixed_now
    return datetime.now(SHANGHAI_TZ)


def format_iso(dt: datetime) -> str:
    """Format a datetime as canonical YYYY-MM-DDTHH:MM:SS+08:00 ISO string."""
    return to_shanghai(dt).replace(microsecond=0).isoformat()


def now_iso() -> str:
    """Return current Beijing time formatted as canonical ISO-8601 string."""
    return format_iso(now())


def parse_iso(value: str) -> datetime:
    """Parse an ISO-8601 datetime string with explicit time into an aware Asia/Shanghai datetime."""
    if not isinstance(value, str):
        raise ValueError("ISO datetime value must be a string")
    candidate = value.strip()
    if not candidate or ":" not in candidate or (
        "T" not in candidate and "t" not in candidate and " " not in candidate
    ):
        raise ValueError("ISO datetime string must include both date and time components")
    parsed = datetime.fromisoformat(candidate)
    return to_shanghai(parsed)


def normalize_iso(value: str) -> str:
    """Parse an ISO datetime string and normalize it to canonical YYYY-MM-DDTHH:MM:SS+08:00."""
    parsed = parse_iso(value)
    if parsed.microsecond != 0:
        raise ValueError("Sub-second precision is not allowed in canonical slot timestamps")
    return format_iso(parsed)


def set_clock(fixed: datetime) -> None:
    """Freeze app.clock.now() to a deterministic Beijing datetime for testing."""
    global _fixed_now
    _fixed_now = to_shanghai(fixed)


def reset_clock() -> None:
    """Restore app.clock.now() back to real wall-clock time."""
    global _fixed_now
    _fixed_now = None


@contextmanager
def frozen_clock(fixed: datetime) -> Iterator[datetime]:
    """Context manager that temporarily freezes the application clock."""
    previous = _fixed_now
    set_clock(fixed)
    try:
        yield now()
    finally:
        if previous is None:
            reset_clock()
        else:
            set_clock(previous)
