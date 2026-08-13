"""yfinance market-data provider adapter.

yfinance supplies volume and avg_volume_20d that the API providers
don't cover. Enable it via MARKET_DATA_PROVIDERS=yfinance in .env.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from stock_signal_scanner.clock import utc_now
from stock_signal_scanner.collectors.base import (
    FieldValue,
    MarketBar,
    PartialMarketSnapshot,
)

LOGGER = logging.getLogger(__name__)


class YFinanceProvider:
    """Market-data provider for yfinance."""

    name = "yfinance"

    def __init__(self) -> None:
        pass

    def fetch_snapshot(self, ticker: str) -> PartialMarketSnapshot | None:
        try:
            import yfinance as yf
            stock = yf.Ticker(ticker)
            fast = getattr(stock, "fast_info", {}) or {}
            info = self._safe_info(stock)

            now = utc_now()
            # yfinance has no observation timestamp — quality degraded
            quality = "degraded"
            price = _as_float(fast.get("last_price") or info.get("currentPrice"))
            previous_close = _as_float(fast.get("previous_close") or info.get("previousClose"))
            volume = _as_int(fast.get("last_volume") or info.get("volume"))
            avg_volume = _as_int(info.get("averageVolume") or info.get("averageDailyVolume10Day"))
            market_cap = _as_int(fast.get("market_cap") or info.get("marketCap"))
            company_name = info.get("shortName") or info.get("longName") or None

            return PartialMarketSnapshot(
                ticker=ticker,
                provider="yfinance",
                company_name=_field_str(company_name, "yfinance", now, quality),
                price=_field(price, "yfinance", now, quality),
                previous_close=_field(previous_close, "yfinance", now, quality),
                volume=_field(volume, "yfinance", now, quality),
                avg_volume_20d=_field(avg_volume, "yfinance", now, quality),
                market_cap=_field(market_cap, "yfinance", now, quality),
            )
        except Exception as exc:
            LOGGER.warning("yfinance snapshot failed ticker=%s error=%s", ticker, exc)
            return None

    def fetch_daily_bars(self, ticker: str, start: date, end: date) -> list[MarketBar]:
        try:
            import yfinance as yf
            stock = yf.Ticker(ticker)
            df = stock.history(start=start.isoformat(), end=(end + timedelta(days=1)).isoformat())
            bars: list[MarketBar] = []
            for idx, row in df.iterrows():
                bar_date = idx.date() if hasattr(idx, "date") else date.fromisoformat(str(idx)[:10])
                bars.append(MarketBar(
                    bar_date=bar_date,
                    open=_as_float(row.get("Open")),
                    high=_as_float(row.get("High")),
                    low=_as_float(row.get("Low")),
                    close=_as_float(row.get("Close")),
                    volume=_as_int(row.get("Volume")),
                    adjusted_close=_as_float(row.get("Adj Close") or row.get("Close")),
                ))
            return bars
        except Exception as exc:
            LOGGER.debug("yfinance bars failed ticker=%s error=%s", ticker, exc)
            return []

    @staticmethod
    def _safe_info(stock) -> dict:
        try:
            return stock.info or {}
        except Exception as exc:
            LOGGER.debug("yfinance info failed: %s", exc)
            return {}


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

