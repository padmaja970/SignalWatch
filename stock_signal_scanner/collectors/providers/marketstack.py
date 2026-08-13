"""Marketstack market-data provider adapter.

Returns: price, previous_close, volume, market_cap, company_name.
Marketstack provides intraday and daily bars on its paid tier.

Endpoint documentation: https://marketstack.com/documentation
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

BASE_URL = "https://api.marketstack.com/v1"


class MarketstackProvider:
    """Market-data provider for Marketstack."""

    name = "marketstack"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def fetch_snapshot(self, ticker: str) -> PartialMarketSnapshot | None:
        if not self.api_key:
            return None
        try:
            response = tracked_get(
                "marketstack",
                f"{BASE_URL}/tickers/{ticker}/intraday/latest",
                params={"access_key": self.api_key, "limit": 2},
                timeout=10.0,
            )
            response.raise_for_status()
            data = response.json()
            items = data.get("data", {}).get("intraday", [])
            if not items:
                # Try the data array directly
                items = data.get("data", [])
                if not items or not isinstance(items, list):
                    return None

            latest = items[0] if isinstance(items, list) else {}
            if not latest:
                return None

            now = utc_now()
            price = _as_float(latest.get("last") or latest.get("close"))
            volume = _as_int(latest.get("volume"))
            prev_close = _as_float(latest.get("previous_close"))

            return PartialMarketSnapshot(
                ticker=ticker,
                provider="marketstack",
                price=_field(price, "marketstack", now),
                previous_close=_field(prev_close, "marketstack", now),
                volume=_field(volume, "marketstack", now),
                market_cap=None,
                avg_volume_20d=None,
            )
        except Exception as exc:
            LOGGER.warning("Marketstack snapshot failed ticker=%s error=%s", ticker, exc)
            return None

    def fetch_daily_bars(self, ticker: str, start: date, end: date) -> list[MarketBar]:
        if not self.api_key:
            return []
        try:
            response = tracked_get(
                "marketstack",
                f"{BASE_URL}/eod",
                params={
                    "access_key": self.api_key,
                    "symbols": ticker,
                    "date_from": start.isoformat(),
                    "date_to": end.isoformat(),
                    "limit": 200,
                },
                timeout=15.0,
            )
            response.raise_for_status()
            data = response.json()
            items = data.get("data", [])
            if not isinstance(items, list):
                return []

            bars: list[MarketBar] = []
            for item in items:
                bar_date_str = item.get("date", "")
                if not bar_date_str:
                    continue
                try:
                    bar_date = date.fromisoformat(bar_date_str[:10])
                except ValueError:
                    continue
                bars.append(MarketBar(
                    bar_date=bar_date,
                    open=_as_float(item.get("open")),
                    high=_as_float(item.get("high")),
                    low=_as_float(item.get("low")),
                    close=_as_float(item.get("close")),
                    volume=_as_int(item.get("volume")),
                    adjusted_close=_as_float(item.get("adj_close")),
                ))
            return bars
        except Exception as exc:
            LOGGER.debug("Marketstack bars failed ticker=%s error=%s", ticker, exc)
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

