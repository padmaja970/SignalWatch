"""Alpha Vantage market-data provider adapter.

Returns: price, previous_close, daily_change_pct, volume.
Does NOT supply: market_cap, avg_volume_20d (free tier limited).
"""

from __future__ import annotations

import logging
from datetime import date

from stock_signal_scanner.clock import utc_now
from stock_signal_scanner.collectors.base import (
    FieldValue,
    MarketBar,
    PartialMarketSnapshot,
)
from stock_signal_scanner.collectors.http_tracker import tracked_get

LOGGER = logging.getLogger(__name__)

BASE_URL = "https://www.alphavantage.co/query"


class AlphaVantageProvider:
    """Market-data provider for Alpha Vantage."""

    name = "alpha_vantage"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def fetch_snapshot(self, ticker: str) -> PartialMarketSnapshot | None:
        if not self.api_key:
            return None
        try:
            response = tracked_get("alpha_vantage", BASE_URL, params={
                "function": "GLOBAL_QUOTE",
                "symbol": ticker,
                "apikey": self.api_key,
            }, timeout=10.0)
            response.raise_for_status()
            data = response.json()
            quote = data.get("Global Quote", {})
            if not quote:
                return None

            now = utc_now()
            # Alpha Vantage Global Quote has no timestamp field — quality degraded
            quality = "degraded"
            return PartialMarketSnapshot(
                ticker=ticker,
                provider="alpha_vantage",
                price=_field(_as_float(quote.get("05. price")), "alpha_vantage", now, quality),
                previous_close=_field(_as_float(quote.get("08. previous close")), "alpha_vantage", now, quality),
                volume=_field(_as_int(quote.get("06. volume")), "alpha_vantage", now, quality),
                daily_change_pct=None,  # Derived by merger
                avg_volume_20d=None,
                market_cap=None,
            )
        except Exception as exc:
            LOGGER.warning("Alpha Vantage snapshot failed ticker=%s error=%s", ticker, exc)
            return None

    def fetch_daily_bars(self, ticker: str, start: date, end: date) -> list[MarketBar]:
        if not self.api_key:
            return []
        try:
            response = tracked_get("alpha_vantage", BASE_URL, params={
                "function": "TIME_SERIES_DAILY",
                "symbol": ticker,
                "outputsize": "compact",
                "apikey": self.api_key,
            }, timeout=15.0)
            response.raise_for_status()
            data = response.json()
            series = data.get("Time Series (Daily)", {})
            bars: list[MarketBar] = []
            for date_str, values in series.items():
                bar_date = date.fromisoformat(date_str)
                if bar_date < start or bar_date > end:
                    continue
                bars.append(MarketBar(
                    bar_date=bar_date,
                    open=_as_float(values.get("1. open")),
                    high=_as_float(values.get("2. high")),
                    low=_as_float(values.get("3. low")),
                    close=_as_float(values.get("4. close")),
                    volume=_as_int(values.get("5. volume")),
                    adjusted_close=_as_float(values.get("5. adjusted close")),
                ))
            return bars
        except Exception as exc:
            LOGGER.debug("Alpha Vantage bars failed ticker=%s error=%s", ticker, exc)
            return []


def _field(value, provider: str, now, quality: str = "normal") -> FieldValue | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and value <= 0:
        return None
    return FieldValue(value=value, provider=provider, observed_at=now, quality=quality)


def _as_float(value: object) -> float | None:
    try:
        return None if value is None else float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _as_int(value: object) -> int | None:
    try:
        return None if value is None else int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None

