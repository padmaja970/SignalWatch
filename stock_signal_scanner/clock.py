"""Centralized clock and run-ID utilities.

All new code must use these helpers instead of constructing timestamps
directly.  Timestamps are stored as timezone-aware UTC; conversion to
America/Chicago happens only at display time.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

UTC = UTC
CST = ZoneInfo("America/Chicago")


def utc_now() -> datetime:
    """Return the current moment as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


def new_run_id(now: datetime | None = None) -> str:
    """Generate a sortable, collision-resistant run identifier in UTC.

    Format: ``YYYYMMDDTHHMMSSffffffZ`` (e.g. ``20260812T131700123456Z``).

    The trailing ``Z`` is now meaningful because the timestamp is genuinely
    UTC, unlike the old code which used Central time with a misleading ``Z``.
    """
    dt = now or utc_now()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt_utc = dt.astimezone(UTC)
    return dt_utc.strftime("%Y%m%dT%H%M%S%f") + "Z"


def to_utc(dt: datetime) -> datetime:
    """Coerce any datetime to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def to_cst(dt: datetime) -> datetime:
    """Coerce any datetime to America/Chicago (for display only)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(CST)
