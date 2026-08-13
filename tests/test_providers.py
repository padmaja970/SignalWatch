"""Tests for market-data provider adapters.

All HTTP calls are mocked with respx — no live network requests occur.
"""

from __future__ import annotations

import httpx
import respx

from stock_signal_scanner.collectors.providers.alpha_vantage import AlphaVantageProvider
from stock_signal_scanner.collectors.providers.finnhub import FinnhubProvider
from stock_signal_scanner.collectors.providers.marketstack import MarketstackProvider

# ---------------------------------------------------------------------------
# Finnhub
# ---------------------------------------------------------------------------

@respx.mock
def test_finnhub_snapshot():
    """Finnhub returns price, previous_close, market_cap."""
    respx.get("https://finnhub.io/api/v1/quote").respond(
        json={"c": 180.0, "o": 178.0, "pc": 175.0, "d": 5.0, "dp": 2.86, "h": 182, "l": 176}
    )
    respx.get("https://finnhub.io/api/v1/stock/profile2").respond(
        json={"name": "Apple Inc.", "marketCapitalization": 2800000, "ticker": "AAPL"}
    )
    provider = FinnhubProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")

    assert snapshot is not None
    assert snapshot.provider == "finnhub"
    assert snapshot.price is not None
    assert snapshot.price.value == 180.0
    assert snapshot.previous_close is not None
    assert snapshot.previous_close.value == 175.0
    assert snapshot.market_cap is not None
    assert snapshot.market_cap.value == 2_800_000_000_000  # Finnhub reports in millions
    assert snapshot.company_name is not None
    assert snapshot.company_name.value == "Apple Inc."
    assert snapshot.volume is None  # Finnhub doesn't supply volume


@respx.mock
def test_finnhub_rejects_zero_price():
    """Finnhub with zero current price returns None (no valid data)."""
    respx.get("https://finnhub.io/api/v1/quote").respond(
        json={"c": 0, "o": 0, "pc": 0}
    )
    respx.get("https://finnhub.io/api/v1/stock/profile2").respond(json={})
    provider = FinnhubProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")

    # All-zero quote → no valid data → None
    assert snapshot is None


@respx.mock
def test_finnhub_handles_stale_price():
    """When current == previous close (stale), use open price."""
    respx.get("https://finnhub.io/api/v1/quote").respond(
        json={"c": 175.0, "o": 183.0, "pc": 175.0}
    )
    respx.get("https://finnhub.io/api/v1/stock/profile2").respond(json={"name": "Test"})
    provider = FinnhubProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")

    assert snapshot is not None
    # Stale detection: current == previous close → use open
    assert snapshot.price is not None
    assert snapshot.price.value == 183.0


# ---------------------------------------------------------------------------
# Alpha Vantage
# ---------------------------------------------------------------------------

@respx.mock
def test_alpha_vantage_snapshot():
    """Alpha Vantage returns price, previous_close, volume."""
    respx.get("https://www.alphavantage.co/query").respond(
        json={
            "Global Quote": {
                "01. symbol": "AAPL",
                "05. price": "180.00",
                "06. volume": "50000000",
                "08. previous close": "175.00",
                "10. change percent": "2.86%",
            }
        }
    )
    provider = AlphaVantageProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")

    assert snapshot is not None
    assert snapshot.provider == "alpha_vantage"
    assert snapshot.price is not None
    assert snapshot.price.value == 180.0
    assert snapshot.volume is not None
    assert snapshot.volume.value == 50_000_000
    assert snapshot.previous_close is not None
    assert snapshot.previous_close.value == 175.0


@respx.mock
def test_alpha_vantage_empty_response():
    """Alpha Vantage with no Global Quote should return None."""
    respx.get("https://www.alphavantage.co/query").respond(json={})
    provider = AlphaVantageProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")
    assert snapshot is None


# ---------------------------------------------------------------------------
# Marketstack
# ---------------------------------------------------------------------------

@respx.mock
def test_marketstack_snapshot():
    """Marketstack returns price and volume."""
    respx.get("https://api.marketstack.com/v1/tickers/AAPL/intraday/latest").respond(
        json={
            "data": {
                "intraday": [
                    {"last": 180.0, "volume": 50_000_000, "previous_close": 175.0},
                ]
            }
        }
    )
    provider = MarketstackProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")

    assert snapshot is not None
    assert snapshot.provider == "marketstack"
    assert snapshot.price is not None
    assert snapshot.price.value == 180.0
    assert snapshot.volume is not None
    assert snapshot.volume.value == 50_000_000


@respx.mock
def test_marketstack_empty_response():
    """Marketstack with no data should return None."""
    respx.get("https://api.marketstack.com/v1/tickers/UNKNOWN/intraday/latest").respond(
        json={"data": {"intraday": []}}
    )
    provider = MarketstackProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("UNKNOWN")
    assert snapshot is None


# ---------------------------------------------------------------------------
# Provider failure handling
# ---------------------------------------------------------------------------

@respx.mock
def test_provider_failure_returns_none():
    """A provider that gets a 500 should return None, not crash."""
    respx.get("https://finnhub.io/api/v1/quote").respond(status_code=500)
    respx.get("https://finnhub.io/api/v1/stock/profile2").respond(status_code=500)
    provider = FinnhubProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")
    assert snapshot is None


@respx.mock
def test_provider_timeout_returns_none():
    """A timeout should be caught, not propagated."""
    respx.get("https://finnhub.io/api/v1/quote").mock(side_effect=httpx.TimeoutException("timeout"))
    provider = FinnhubProvider(api_key="test_key")
    snapshot = provider.fetch_snapshot("AAPL")
    assert snapshot is None
