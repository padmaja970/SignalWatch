"""Finnhub market-data provider adapter.

Returns partial snapshots: price, previous_close, daily_change_pct,
market_cap, and company_name.  Does NOT supply volume or avg_volume_20d
on the free tier.
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime

from stock_signal_scanner.clock import utc_now
from stock_signal_scanner.collectors.base import (
    QUALITY_NORMAL,
    FieldValue,
    MarketBar,
    PartialMarketSnapshot,
)
from stock_signal_scanner.collectors.http_tracker import tracked_get

LOGGER = logging.getLogger(__name__)

QUOTE_URL = "https://finnhub.io/api/v1/quote"
PROFILE_URL = "https://finnhub.io/api/v1/stock/profile2"
CANDLE_URL = "https://finnhub.io/api/v1/stock/candle"


class FinnhubProvider:
    """Market-data provider for Finnhub."""

    name = "finnhub"

    def __init__(self, api_key: str, delay_seconds: float = 0.25) -> None:
        self.api_key = api_key
        self.delay_seconds = delay_seconds
        self._profiles: dict[str, dict] = {}

    def fetch_snapshot(self, ticker: str) -> PartialMarketSnapshot | None:
        if not self.api_key:
            return None
        try:
            quote_data = self._fetch_quote(ticker)
            if quote_data is None:
                return None
            profile_data = self._fetch_profile(ticker)

            # Parse observation timestamp from Finnhub response (Unix epoch)
            quote_ts = quote_data.get("t")
            if quote_ts and isinstance(quote_ts, (int, float)) and quote_ts > 0:
                observed_at = datetime.fromtimestamp(int(quote_ts), tz=utc_now().tzinfo)
            else:
                observed_at = None  # Degraded: no timestamp available
            now = observed_at or utc_now()

            current_val = _as_float(quote_data.get("c"))
            open_price = _as_float(quote_data.get("o"))
            previous = _as_float(quote_data.get("pc"))

            # Stale-price detection: if current equals previous close,
            # market hasn't opened yet — use open price
            if current_val and previous and abs(current_val - previous) < 0.01:
                price_val: float | None = open_price if open_price else current_val
            else:
                price_val = current_val

            market_cap_m = profile_data.get("marketCapitalization") if profile_data else None
            market_cap = int(market_cap_m * 1_000_000) if market_cap_m else None
            company_name = profile_data.get("name") if profile_data else None

            # If no timestamp was available, mark quality as degraded
            quality = "degraded" if observed_at is None else QUALITY_NORMAL

            return PartialMarketSnapshot(
                ticker=ticker,
                provider="finnhub",
                company_name=_field(company_name, "finnhub", now, quality),
                price=_field(price_val, "finnhub", now, quality),
                previous_close=_field(previous, "finnhub", now, quality),
                volume=None,
                avg_volume_20d=None,
                market_cap=_field(market_cap, "finnhub", now, quality),
            )
        except Exception as exc:
            LOGGER.warning("Finnhub snapshot failed ticker=%s error=%s", ticker, exc)
            return None

    def fetch_daily_bars(
        self, ticker: str, start: date, end: date
    ) -> list[MarketBar]:
        if not self.api_key:
            return []
        try:
            params = {
                "symbol": ticker,
                "resolution": "D",
                "from": int(datetime.combine(start, datetime.min.time()).timestamp()),
                "to": int(datetime.combine(end, datetime.min.time()).timestamp()),
                "token": self.api_key,
            }
            response = tracked_get("finnhub", CANDLE_URL, params=params, timeout=10.0)
            response.raise_for_status()
            data = response.json()
            if data.get("s") != "ok":
                return []
            timestamps = data.get("t", [])
            volumes = data.get("v", [])
            opens = data.get("o", [])
            closes = data.get("c", [])
            highs = data.get("h", [])
            lows = data.get("l", [])
            bars: list[MarketBar] = []
            for i in range(len(timestamps)):
                bars.append(MarketBar(
                    bar_date=date.fromtimestamp(timestamps[i]),
                    open=_as_float(opens[i]) if i < len(opens) else None,
                    high=_as_float(highs[i]) if i < len(highs) else None,
                    low=_as_float(lows[i]) if i < len(lows) else None,
                    close=_as_float(closes[i]) if i < len(closes) else None,
                    volume=_as_int(volumes[i]) if i < len(volumes) else None,
                ))
            time.sleep(self.delay_seconds)
            return bars
        except Exception as exc:
            LOGGER.debug("Finnhub bars failed ticker=%s error=%s", ticker, exc)
            return []

    def prefetch_profiles(self, tickers: list[str]) -> None:
        """Pre-fetch company profiles for a batch of tickers."""
        if not self.api_key:
            return
        LOGGER.info("Prefetching Finnhub profiles for %s tickers", len(tickers))
        for ticker in tickers:
            self._fetch_profile(ticker)
            time.sleep(0.05)

    def _fetch_quote(self, ticker: str) -> dict | None:
        response = tracked_get("finnhub", QUOTE_URL, params={"symbol": ticker, "token": self.api_key}, timeout=10.0)
        response.raise_for_status()
        data: dict = response.json()
        if not data or data.get("c") == 0 and data.get("o") == 0:
            return None
        return data

    def _fetch_profile(self, ticker: str) -> dict | None:
        if ticker in self._profiles:
            return self._profiles[ticker]
        try:
            response = tracked_get("finnhub", PROFILE_URL, params={"symbol": ticker, "token": self.api_key}, timeout=10.0)
            response.raise_for_status()
            data: dict = response.json()
            if data and "ticker" in data:
                self._profiles[ticker] = data
                return data
        except Exception as exc:
            LOGGER.debug("Finnhub profile failed ticker=%s error=%s", ticker, exc)
        return None


def _field(value, provider: str, now: datetime, quality: str = QUALITY_NORMAL) -> FieldValue | None:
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

