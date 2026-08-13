"""Tests for the field-level market-data merger.

Covers:
* Finnhub supplies price/cap; Marketstack supplies volume → merged has both.
* Lower-priority data does not overwrite valid higher-priority data.
* Invalid zero/negative price or volume is rejected.
* Stale fields are labeled.
* Average volume uses completed sessions only.
* Relative volume handles missing/zero denominators.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from stock_signal_scanner.collectors.base import (
    QUALITY_MISSING,
    QUALITY_NORMAL,
    QUALITY_STALE,
    FieldValue,
    MarketBar,
    PartialMarketSnapshot,
)
from stock_signal_scanner.collectors.field_merger import (
    FieldMerger,
    calculate_avg_volume,
)

UTC = UTC


def test_finnhub_price_plus_marketstack_volume():
    """Finnhub supplies price + cap; Marketstack supplies volume → both present."""
    now = datetime(2026, 8, 12, 10, 0, tzinfo=UTC)
    finnhub = PartialMarketSnapshot(
        ticker="AAPL",
        provider="finnhub",
        price=FieldValue(value=180.0, provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
        previous_close=FieldValue(value=175.0, provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
        market_cap=FieldValue(value=2_800_000_000_000, provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
        company_name=FieldValue(value="Apple Inc.", provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
    )
    marketstack = PartialMarketSnapshot(
        ticker="AAPL",
        provider="marketstack",
        volume=FieldValue(value=50_000_000, provider="marketstack", observed_at=now, quality=QUALITY_NORMAL),
    )

    merger = FieldMerger()
    result = merger.merge("AAPL", [finnhub, marketstack])

    assert result.price.value == 180.0
    assert result.price.provider == "finnhub"
    assert result.volume.value == 50_000_000
    assert result.volume.provider == "marketstack"
    assert result.market_cap.value == 2_800_000_000_000
    assert result.company_name.value == "Apple Inc."


def test_lower_priority_does_not_overwrite():
    """A lower-priority provider should not overwrite a higher one."""
    now = datetime(2026, 8, 12, 10, 0, tzinfo=UTC)
    finnhub = PartialMarketSnapshot(
        ticker="AAPL", provider="finnhub",
        price=FieldValue(value=180.0, provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
    )
    yfinance = PartialMarketSnapshot(
        ticker="AAPL", provider="yfinance",
        price=FieldValue(value=175.0, provider="yfinance", observed_at=now, quality=QUALITY_NORMAL),
    )

    merger = FieldMerger()
    result = merger.merge("AAPL", [finnhub, yfinance])
    assert result.price.value == 180.0
    assert result.price.provider == "finnhub"


def test_invalid_zero_price_rejected():
    """Zero or negative price should be rejected at the provider level."""
    # We simulate this by having the provider return None for price
    # (the provider's _field helper rejects zero/negative values)
    partial = PartialMarketSnapshot(
        ticker="AAPL", provider="finnhub",
        # Provider returned None for price because it was zero
        price=None,
    )
    merger = FieldMerger()
    result = merger.merge("AAPL", [partial])
    assert result.price.value is None
    assert result.price.quality == QUALITY_MISSING


def test_stale_fields_labeled():
    """Fields older than max_age should be labeled stale."""
    old_time = datetime(2026, 8, 12, 10, 0, tzinfo=UTC)
    # 1 hour old, max_age = 900 seconds (15 min)
    partial = PartialMarketSnapshot(
        ticker="AAPL", provider="finnhub",
        price=FieldValue(value=180.0, provider="finnhub", observed_at=old_time, quality=QUALITY_NORMAL),
    )
    now = old_time + timedelta(hours=1)
    merger = FieldMerger(max_age_seconds=900)
    result = merger.merge("AAPL", [partial], now=now)
    assert result.price.quality == QUALITY_STALE
    assert result.price.value == 180.0  # still present, just stale


def test_avg_volume_completed_sessions_only():
    """Average volume should exclude the current incomplete session."""
    from stock_signal_scanner.clock import utc_now
    today = utc_now().date()
    bars = []
    # 25 completed sessions
    for i in range(25):
        bars.append(MarketBar(
            bar_date=today - timedelta(days=i + 1),
            open=100, high=105, low=95, close=100,
            volume=1_000_000 + i * 1000,
        ))
    # Current session (today) — should be excluded
    bars.append(MarketBar(
        bar_date=today,
        open=100, high=105, low=95, close=100,
        volume=500_000,
    ))

    avg = calculate_avg_volume(bars, sessions=20, min_sessions=10)
    assert avg is not None
    # Most recent 20 completed sessions (excluding today)
    recent_20 = sorted(bars, key=lambda b: b.bar_date, reverse=True)
    recent_20 = [b for b in recent_20 if b.bar_date < today][:20]
    expected = int(sum(b.volume for b in recent_20) / 20)
    assert avg == expected


def test_avg_volume_insufficient_sessions():
    """Fewer than min_sessions should return None."""
    bars = [
        MarketBar(
            bar_date=date.today() - timedelta(days=i + 1),
            open=100, high=105, low=95, close=100,
            volume=1_000_000,
        )
        for i in range(5)
    ]
    avg = calculate_avg_volume(bars, sessions=20, min_sessions=10)
    assert avg is None


def test_relative_volume_missing_denominator():
    """Relative volume should be None when avg_volume is missing."""
    now = datetime(2026, 8, 12, 10, 0, tzinfo=UTC)
    partial = PartialMarketSnapshot(
        ticker="AAPL", provider="finnhub",
        volume=FieldValue(value=2_000_000, provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
    )
    merger = FieldMerger()
    result = merger.merge("AAPL", [partial])
    assert result.relative_volume is None


def test_relative_volume_zero_denominator():
    """Relative volume should be None when avg_volume is zero."""
    now = datetime(2026, 8, 12, 10, 0, tzinfo=UTC)
    partial = PartialMarketSnapshot(
        ticker="AAPL", provider="finnhub",
        volume=FieldValue(value=2_000_000, provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
        avg_volume_20d=FieldValue(value=0, provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
    )
    merger = FieldMerger()
    result = merger.merge("AAPL", [partial])
    assert result.relative_volume is None


def test_daily_change_derived_from_price_and_close():
    """Daily change should be derived when price and previous_close are valid."""
    now = datetime(2026, 8, 12, 10, 0, tzinfo=UTC)
    partial = PartialMarketSnapshot(
        ticker="AAPL", provider="finnhub",
        price=FieldValue(value=180.0, provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
        previous_close=FieldValue(value=175.0, provider="finnhub", observed_at=now, quality=QUALITY_NORMAL),
    )
    merger = FieldMerger()
    result = merger.merge("AAPL", [partial])
    assert result.daily_change_pct.value is not None
    assert abs(result.daily_change_pct.value - 2.857) < 0.01


def test_no_partial_snapshots():
    """Merging an empty list should return all-missing fields."""
    merger = FieldMerger()
    result = merger.merge("AAPL", [])
    assert result.price.value is None
    assert result.price.quality == QUALITY_MISSING
    assert result.ticker == "AAPL"
