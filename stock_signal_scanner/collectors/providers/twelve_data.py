"""Twelve Data market-data provider adapter.

Returns: price, previous_close, volume, company_name.
Does NOT supply: avg_volume_20d, market_cap.

Note: The old code used the ``demo`` API key.  This adapter requires
a real key.  Twelve Data should NOT be used in production with the
demo credential.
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

BASE_URL = "https://api.twelvedata.com"


class TwelveDataProvider:
    """Market-data provider for Twelve Data."""

    name = "twelve_data"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def fetch_snapshot(self, ticker: str) -> PartialMarketSnapshot | None:
        if not self.api_key:
            return None
        try:
            response = tracked_get(
                "twelve_data",
                f"{BASE_URL}/quote",
                params={"symbol": ticker, "apikey": self.api_key},
                timeout=10.0,
            )
            response.raise_for_status()
            data = response.json()
            if data.get("status") == "error" or "code" in data:
                return None

            now = utc_now()
            return PartialMarketSnapshot(
                ticker=ticker,
                provider="twelve_data",
                company_name=_field_str(data.get("name"), "twelve_data", now),
                price=_field(_as_float(data.get("close")), "twelve_data", now),
                previous_close=_field(_as_float(data.get("previous_close")), "twelve_data", now),
                volume=_field(_as_int(data.get("volume")), "twelve_data", now),
                avg_volume_20d=None,
                market_cap=None,
            )
        except Exception as exc:
            LOGGER.warning("Twelve Data snapshot failed ticker=%s error=%s", ticker, exc)
            return None

    def fetch_daily_bars(self, ticker: str, start: date, end: date) -> list[MarketBar]:
        if not self.api_key:
            return []
        try:
            response = tracked_get(
                "twelve_data",
                f"{BASE_URL}/time_series",
                params={
                    "symbol": ticker,
                    "interval": "1day",
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                    "apikey": self.api_key,
                    "format": "JSON",
                },
                timeout=15.0,
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, list):
                return []

            bars: list[MarketBar] = []
            for item in data:
                try:
                    bar_date = date.fromisoformat(item.get("datetime", "")[:10])
                except ValueError:
                    continue
                bars.append(MarketBar(
                    bar_date=bar_date,
                    open=_as_float(item.get("open")),
                    high=_as_float(item.get("high")),
                    low=_as_float(item.get("low")),
                    close=_as_float(item.get("close")),
                    volume=_as_int(item.get("volume")),
                ))
            return bars
        except Exception as exc:
            LOGGER.debug("Twelve Data bars failed ticker=%s error=%s", ticker, exc)
            return []


def _field(value, provider: str, now, quality: str = "normal") -> FieldValue | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and value <= 0:
        return None
    return FieldValue(value=value, provider=provider, observed_at=now, quality=quality)


def _field_str(value, provider: str, now, quality: str = "normal") -> FieldValue | None:
    if value is None or not str(value).strip():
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

