"""Tests for the clock and run-ID utilities."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from stock_signal_scanner.clock import CST, new_run_id, to_cst, to_utc, utc_now


def test_utc_now_returns_timezone_aware_utc():
    now = utc_now()
    assert now.tzinfo is not None
    assert now.utcoffset() == UTC.utcoffset(now)


def test_new_run_id_format():
    run_id = new_run_id()
    assert run_id.endswith("Z")
    # YYYYMMDDTHHMMSS + 6 digits micro + Z = 21 chars
    assert len(run_id) == 22
    assert run_id[8] == "T"
    assert run_id.isdigit() or run_id.replace("Z", "").replace("T", "").isdigit()


def test_new_run_id_is_utc_not_cst():
    """The Z suffix must mean UTC, not Central time."""
    fixed_utc = datetime(2026, 8, 12, 13, 17, 0, tzinfo=UTC)
    run_id = new_run_id(fixed_utc)
    assert run_id == "20260812T131700000000Z"

    # Same moment in CST is 08:17 — must NOT appear in the ID
    fixed_cst = fixed_utc.astimezone(ZoneInfo("America/Chicago"))
    run_id_from_cst = new_run_id(fixed_cst)
    assert run_id_from_cst == "20260812T131700000000Z"


def test_new_run_id_uniqueness():
    ids = {new_run_id() for _ in range(1000)}
    assert len(ids) == 1000  # Microsecond precision gives uniqueness


def test_new_run_id_sortable():
    older = new_run_id(datetime(2026, 1, 1, tzinfo=UTC))
    newer = new_run_id(datetime(2026, 1, 2, tzinfo=UTC))
    assert older < newer


def test_to_utc_naive_datetime():
    naive = datetime(2026, 8, 12, 10, 0, 0)
    result = to_utc(naive)
    assert result.tzinfo == UTC


def test_to_utc_already_utc():
    dt = datetime(2026, 8, 12, 10, 0, 0, tzinfo=UTC)
    result = to_utc(dt)
    assert result == dt


def test_to_cst_converts():
    dt = datetime(2026, 8, 12, 13, 0, 0, tzinfo=UTC)
    cst_dt = to_cst(dt)
    assert cst_dt.tzinfo == CST
    # UTC 13:00 in August = CDT (UTC-5), so 08:00
    assert cst_dt.hour == 8
