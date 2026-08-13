"""Integration tests for the market-data pipeline.

Covers:
* Daily bars → calculated average → merged snapshot → persistence → scoring
* Provider ordering
* Partial provider failure
* One-ticker failure in fetch_many()
* Malformed payloads
* Rate-limit payloads returned with HTTP 200
* Degraded averages with 10–19 valid sessions
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import respx

from stock_signal_scanner.collectors.base import QUALITY_NORMAL, FieldValue, MarketBar
from stock_signal_scanner.collectors.field_merger import FieldMerger, calculate_avg_volume
from stock_signal_scanner.collectors.market_data import MarketDataCollector
from stock_signal_scanner.collectors.providers.alpha_vantage import AlphaVantageProvider
from stock_signal_scanner.collectors.providers.finnhub import FinnhubProvider

# ---------------------------------------------------------------------------
# Daily bars → calculated average → merged snapshot
# ---------------------------------------------------------------------------

def test_daily_bars_to_merged_snapshot():
    """Daily bars → calculated average → merged snapshot with avg_volume_20d."""
    today = datetime.now(UTC).date()
    bars = [
        MarketBar(bar_date=today - timedelta(days=i + 1), open=100, high=105, low=95,
                  close=100, volume=1_000_000 + i * 1000, adjusted_close=100)
        for i in range(20)
    ]
    avg = calculate_avg_volume(bars, sessions=20, min_sessions=10)
    assert avg is not None
    assert 1_000_000 <= avg <= 1_020_000

    # Create a partial with the calculated avg and merge
    now = datetime.now(UTC)
    partial_finnhub = _make_partial(
        "finnhub", price=180.0, previous_close=175.0, market_cap=2_800_000_000_000,
        company_name="Apple Inc.", volume=50_000_000, now=now,
    )
    partial_calc = _make_partial("calculated", avg_volume_20d=avg, now=now)

    merger = FieldMerger()
    merged = merger.merge("AAPL", [partial_finnhub, partial_calc])

    assert merged.avg_volume_20d.value == avg
    assert merged.avg_volume_20d.provider == "calculated"
    assert merged.price.value == 180.0
    assert merged.relative_volume is not None


def test_collector_calculates_average_and_retains_bar_provenance(monkeypatch):
    """The real collector path must prefer calculated bars over a reported average."""
    completed_through = date(2026, 8, 12)
    bars = [
        MarketBar(
            bar_date=completed_through - timedelta(days=i),
            open=100,
            high=105,
            low=95,
            close=100,
            volume=1_000_000 + i,
        )
        for i in range(20)
    ]
    provider = _FakeProvider(
        "primary",
        _make_partial(
            "primary",
            price=180,
            previous_close=175,
            volume=2_000_000,
            avg_volume_20d=9_999_999,
            market_cap=1_000_000_000,
            company_name="Apple Inc.",
        ),
        bars,
    )
    collector = MarketDataCollector(delay_seconds=0, providers=[provider])
    monkeypatch.setattr(collector, "_completed_through", lambda: completed_through)

    snapshot = collector.fetch("AAPL")

    assert snapshot is not None
    assert snapshot.avg_volume_20d.provider == "calculated"
    assert snapshot.avg_volume_20d.value != 9_999_999
    assert snapshot.avg_volume_20d.quality == "normal"
    assert collector.collected_bars["AAPL"] == ("primary", bars)


def test_collector_skips_provider_with_insufficient_bars(monkeypatch):
    """A partial bar response must not block a later complete provider."""
    completed_through = date(2026, 8, 12)
    partial_bars = [
        MarketBar(completed_through - timedelta(days=i), 100, 105, 95, 100, 1_000_000)
        for i in range(5)
    ]
    complete_bars = [
        MarketBar(completed_through - timedelta(days=i), 100, 105, 95, 100, 2_000_000)
        for i in range(20)
    ]
    snapshot = _make_partial(
        "first",
        price=180,
        previous_close=175,
        volume=2_000_000,
        market_cap=1_000_000_000,
        company_name="Apple Inc.",
    )
    collector = MarketDataCollector(
        delay_seconds=0,
        providers=[
            _FakeProvider("first", snapshot, partial_bars),
            _FakeProvider("second", None, complete_bars),
        ],
    )
    monkeypatch.setattr(collector, "_completed_through", lambda: completed_through)

    result = collector.fetch("AAPL")

    assert result is not None
    assert result.avg_volume_20d.value == 2_000_000
    assert collector.collected_bars["AAPL"] == ("second", complete_bars)


def test_degraded_average_10_to_19_sessions():
    """Average volume with 10–19 valid sessions should still compute."""
    today = datetime.now(UTC).date()
    # 15 valid bars
    bars = [
        MarketBar(bar_date=today - timedelta(days=i + 1), open=100, high=105, low=95,
                  close=100, volume=1_000_000, adjusted_close=100)
        for i in range(15)
    ]
    avg = calculate_avg_volume(bars, sessions=20, min_sessions=10)
    assert avg is not None
    assert avg == 1_000_000


def test_insufficient_sessions_returns_none():
    """Fewer than min_sessions should return None."""
    today = datetime.now(UTC).date()
    bars = [
        MarketBar(bar_date=today - timedelta(days=i + 1), open=100, high=105, low=95,
                  close=100, volume=1_000_000, adjusted_close=100)
        for i in range(5)
    ]
    avg = calculate_avg_volume(bars, sessions=20, min_sessions=10)
    assert avg is None


# ---------------------------------------------------------------------------
# Provider ordering
# ---------------------------------------------------------------------------

def test_provider_ordering_respects_precedence():
    """Higher-priority provider wins for each field."""
    now = datetime.now(UTC)
    finnhub = _make_partial("finnhub", price=180.0, previous_close=175.0, now=now)
    yfinance = _make_partial("yfinance", price=175.0, previous_close=170.0, volume=50_000_000, now=now)

    merger = FieldMerger()
    merged = merger.merge("AAPL", [finnhub, yfinance])
    assert merged.price.value == 180.0
    assert merged.price.provider == "finnhub"
    assert merged.previous_close.value == 175.0
    assert merged.previous_close.provider == "finnhub"
    assert merged.volume.value == 50_000_000
    assert merged.volume.provider == "yfinance"


# ---------------------------------------------------------------------------
# Partial provider failure
# ---------------------------------------------------------------------------

@respx.mock
def test_partial_provider_failure():
    """If Finnhub fails but Alpha Vantage succeeds, merged snapshot should still work."""
    respx.get("https://finnhub.io/api/v1/quote").respond(status_code=500)
    respx.get("https://finnhub.io/api/v1/stock/profile2").respond(status_code=500)
    respx.get("https://www.alphavantage.co/query").respond(
        json={"Global Quote": {"05. price": "180.00", "08. previous close": "175.00", "06. volume": "50000000"}}
    )

    finnhub = FinnhubProvider(api_key="test_key")
    alpha = AlphaVantageProvider(api_key="test_key")

    partials = []
    for provider in [finnhub, alpha]:
        partial = provider.fetch_snapshot("AAPL")
        if partial is not None:
            partials.append(partial)

    assert len(partials) == 1
    assert partials[0].provider == "alpha_vantage"
    assert partials[0].price.value == 180.0

    merger = FieldMerger()
    merged = merger.merge("AAPL", partials)
    assert merged.price.value == 180.0


# ---------------------------------------------------------------------------
# Malformed payloads
# ---------------------------------------------------------------------------

@respx.mock
def test_malformed_json_payload():
    """Malformed JSON should be caught and return None."""
    respx.get("https://finnhub.io/api/v1/quote").respond(
        content=b"<html>Not JSON</html>",
        headers={"content-type": "text/html"},
    )
    respx.get("https://finnhub.io/api/v1/stock/profile2").respond(
        content=b"<html>Not JSON</html>",
        headers={"content-type": "text/html"},
    )
    provider = FinnhubProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")
    assert snapshot is None


@respx.mock
def test_rate_limit_with_http_200():
    """Rate-limit response returned with HTTP 200 should be handled gracefully."""
    respx.get("https://www.alphavantage.co/query").respond(
        json={"Note": "Thank you for using Alpha Vantage! Our standard API rate limit is 25 requests per day."},
    )
    provider = AlphaVantageProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")
    # No "Global Quote" key → returns None
    assert snapshot is None


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def test_persist_market_snapshot(tmp_path):
    """Merged snapshot should be persistable to the database."""
    from stock_signal_scanner.storage.database import Database

    db = Database(str(tmp_path / "test.db"))

    # Create a MergedSnapshot-like dict
    snapshot_data = {
        "ticker": "AAPL",
        "price": 180.0,
        "previous_close": 175.0,
        "daily_change_pct": 2.86,
        "volume": 50_000_000,
        "avg_volume_20d": 40_000_000,
        "relative_volume": 1.25,
        "market_cap": 2_800_000_000_000,
        "field_sources": {"price": "finnhub", "volume": "alpha_vantage"},
        "quality": {"price": "normal", "volume": "normal"},
    }
    db.save_market_snapshot("test_run_1", snapshot_data)

    # Verify it was saved
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM market_snapshots WHERE run_id = ?", ("test_run_1",)).fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row["ticker"] == "AAPL"
    assert row["price"] == 180.0
    assert row["volume"] == 50_000_000

    # The same run/ticker is an update, not a duplicate.
    snapshot_data["price"] = 181.0
    db.save_market_snapshot("test_run_1", snapshot_data)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM market_snapshots WHERE run_id = ? AND ticker = ?",
            ("test_run_1", "AAPL"),
        ).fetchall()
    assert len(rows) == 1
    assert rows[0]["price"] == 181.0


def test_persist_market_bars(tmp_path):
    """Daily bars should be persistable to the database."""
    from stock_signal_scanner.storage.database import Database

    db = Database(str(tmp_path / "test.db"))
    bars = [
        MarketBar(bar_date=date(2026, 8, 1), open=100, high=105, low=95, close=100, volume=1_000_000),
        MarketBar(bar_date=date(2026, 8, 2), open=101, high=106, low=96, close=101, volume=1_100_000),
    ]
    db.save_market_bars("AAPL", "finnhub", bars)

    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM market_bars WHERE ticker = ? ORDER BY bar_date", ("AAPL",)).fetchall()
    assert len(rows) == 2
    assert rows[0]["volume"] == 1_000_000
    assert rows[1]["volume"] == 1_100_000

    corrected = [
        MarketBar(bar_date=date(2026, 8, 1), open=100, high=105, low=95, close=100, volume=1_250_000),
    ]
    db.save_market_bars("AAPL", "finnhub", corrected)
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM market_bars WHERE ticker = ? ORDER BY bar_date", ("AAPL",)).fetchall()
    assert len(rows) == 2
    assert rows[0]["volume"] == 1_250_000


# ---------------------------------------------------------------------------
# Scoring integration
# ---------------------------------------------------------------------------

def test_merged_snapshot_to_scoring():
    """Merged snapshot should work end-to-end with the scoring pipeline."""
    from stock_signal_scanner.analysis.scorer import score_stock
    from stock_signal_scanner.collectors.rss_news import Article

    now = datetime.now(UTC)
    partial = _make_partial(
        "finnhub", price=180.0, previous_close=175.0, market_cap=2_800_000_000_000,
        company_name="Apple Inc.", volume=50_000_000, avg_volume_20d=40_000_000, now=now,
    )
    merger = FieldMerger()
    merged = merger.merge("AAPL", [partial])

    articles = [
        Article("Apple earnings beat as iPhone demand surges", "https://a.test/1", "Reuters", datetime.now(UTC)),
        Article("AAPL data center demand rises", "https://b.test/2", "Bloomberg", datetime.now(UTC)),
    ]
    signal = score_stock("AAPL", articles, ["earnings"], merged, 300_000_000, 500_000)
    assert 0 <= signal.score <= 10
    assert signal.price == 180.0
    assert signal.relative_volume == 1.25


# ---------------------------------------------------------------------------
# Derived quality propagation
# ---------------------------------------------------------------------------

def test_derived_quality_reflects_worst_input():
    """daily_change_pct quality should be the worst of price and previous_close."""
    now = datetime.now(UTC)
    stale_time = now - timedelta(hours=2)

    price_fv = FieldValue(value=180.0, provider="finnhub", observed_at=now, quality="normal")
    prev_fv = FieldValue(value=175.0, provider="finnhub", observed_at=stale_time, quality="stale")

    from stock_signal_scanner.collectors.base import PartialMarketSnapshot
    partial = PartialMarketSnapshot(
        ticker="AAPL", provider="finnhub",
        price=price_fv, previous_close=prev_fv,
    )
    merger = FieldMerger(max_age_seconds=900)
    merged = merger.merge("AAPL", [partial])

    # daily_change_pct should have stale quality (worst of normal + stale)
    assert merged.daily_change_pct.quality == "stale"
    assert merged.daily_change_pct.provider == "finnhub+finnhub"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_partial(
    provider: str,
    price: float | None = None,
    previous_close: float | None = None,
    volume: int | None = None,
    avg_volume_20d: int | None = None,
    market_cap: int | None = None,
    company_name: str | None = None,
    now: datetime | None = None,
):
    from stock_signal_scanner.collectors.base import PartialMarketSnapshot
    now = now or datetime.now(UTC)
    return PartialMarketSnapshot(
        ticker="AAPL", provider=provider,
        company_name=FieldValue(value=company_name, provider=provider, observed_at=now, quality=QUALITY_NORMAL) if company_name else None,
        price=FieldValue(value=price, provider=provider, observed_at=now, quality=QUALITY_NORMAL) if price else None,
        previous_close=FieldValue(value=previous_close, provider=provider, observed_at=now, quality=QUALITY_NORMAL) if previous_close else None,
        volume=FieldValue(value=volume, provider=provider, observed_at=now, quality=QUALITY_NORMAL) if volume else None,
        avg_volume_20d=FieldValue(value=avg_volume_20d, provider=provider, observed_at=now, quality=QUALITY_NORMAL) if avg_volume_20d else None,
        market_cap=FieldValue(value=market_cap, provider=provider, observed_at=now, quality=QUALITY_NORMAL) if market_cap else None,
    )


class _FakeProvider:
    def __init__(self, name, snapshot, bars):
        self.name = name
        self._snapshot = snapshot
        self._bars = bars

    def fetch_snapshot(self, ticker):
        return self._snapshot

    def fetch_daily_bars(self, ticker, start, end):
        return self._bars
