from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import yfinance as yf

from stock_signal_scanner.collectors.http_tracker import tracked_get
from stock_signal_scanner.config import settings

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class MarketSnapshot:
    ticker: str
    company_name: str = ""
    price: float | None = None
    previous_close: float | None = None
    daily_change_pct: float | None = None
    volume: int | None = None
    avg_volume: int | None = None
    market_cap: int | None = None

    @property
    def relative_volume(self) -> float | None:
        if not self.volume or not self.avg_volume:
            return None
        return self.volume / self.avg_volume


class MarketDataCollector:
    """Fetch market data from multiple sources with fallback.

    Priority: Finnhub → Alpha Vantage → Twelve Data → yfinance (last resort)

    Finnhub is preferred: 60 calls/minute, no key needed for some endpoints,
    but we use the user's key for reliable access.
    """

    def __init__(self, delay_seconds: float = 0.25) -> None:
        self.delay_seconds = delay_seconds
        self.finnhub_key = settings.finnhub_api_key
        self.alpha_key = settings.alpha_vantage_key
        self._finnhub_profiles: dict[str, dict] = {}

    def fetch_many(self, tickers: set[str]) -> dict[str, MarketSnapshot]:
        ticker_list = sorted(tickers)
        LOGGER.info("Fetching market data tickers=%s", len(ticker_list))

        # Pre-fetch Finnhub profiles (company names + market caps) in batch
        if self.finnhub_key:
            self._prefetch_finnhub_profiles(ticker_list)

        snapshots: dict[str, MarketSnapshot] = {}
        for index, ticker in enumerate(ticker_list, start=1):
            LOGGER.info("Fetching market data ticker=%s progress=%s/%s", ticker, index, len(ticker_list))
            snapshot = self.fetch(ticker)
            if snapshot:
                snapshots[ticker] = snapshot
            time.sleep(self.delay_seconds)
        LOGGER.info("Finished market data fetched=%s requested=%s", len(snapshots), len(ticker_list))
        return snapshots

    def fetch(self, ticker: str) -> MarketSnapshot | None:
        # Try Finnhub first (fastest, most reliable)
        if self.finnhub_key:
            snapshot = self._fetch_finnhub(ticker)
            if snapshot:
                return snapshot

        # Try Alpha Vantage
        if self.alpha_key:
            snapshot = self._fetch_alpha_vantage(ticker)
            if snapshot:
                return snapshot

        # Try Twelve Data (free tier, no key needed for some endpoints)
        snapshot = self._fetch_twelve_data(ticker)
        if snapshot:
            return snapshot

        # Last resort: yfinance
        return self._fetch_yfinance(ticker)

    def _prefetch_finnhub_profiles(self, tickers: list[str]) -> None:
        """Fetch company profiles for all tickers to get names + market caps."""
        LOGGER.info("Prefetching Finnhub profiles for %s tickers", len(tickers))
        for ticker in tickers:
            try:
                response = tracked_get(
                    "finnhub",
                    "https://finnhub.io/api/v1/stock/profile2",
                    params={"symbol": ticker, "token": self.finnhub_key},
                    timeout=10.0,
                )
                response.raise_for_status()
                data = response.json()
                if data and "ticker" in data:
                    self._finnhub_profiles[ticker] = data
            except Exception as exc:
                LOGGER.debug("Finnhub profile failed ticker=%s error=%s", ticker, exc)
            time.sleep(0.05)  # Brief delay to respect rate limits

    def _fetch_finnhub(self, ticker: str) -> MarketSnapshot | None:
        try:
            response = tracked_get(
                "finnhub",
                "https://finnhub.io/api/v1/quote",
                params={"symbol": ticker, "token": self.finnhub_key},
                timeout=10.0,
            )
            response.raise_for_status()
            data = response.json()
            current = self._as_float(data.get("c"))          # current price
            open_price = self._as_float(data.get("o"))       # open price
            previous = self._as_float(data.get("pc"))       # previous close

            # Before market open (9:30 AM EST / 8:30 AM CST), 'c' is stale.
            # Use 'o' if current equals previous close (stale), else use 'c'.
            if current and previous and abs(current - previous) < 0.01:
                price = open_price if open_price else current
            else:
                price = current

            change = ((price - previous) / previous * 100) if price and previous else None

            profile = self._finnhub_profiles.get(ticker, {})
            market_cap_millions = profile.get("marketCapitalization")
            market_cap = int(market_cap_millions * 1_000_000) if market_cap_millions else None

            return MarketSnapshot(
                ticker=ticker,
                company_name=profile.get("name") or ticker,
                price=price,
                previous_close=previous,
                daily_change_pct=change,
                volume=None,
                avg_volume=None,
                market_cap=market_cap,
            )
        except Exception as exc:
            LOGGER.debug("Finnhub quote failed ticker=%s error=%s", ticker, exc)
            return None

    def _fetch_alpha_vantage(self, ticker: str) -> MarketSnapshot | None:
        try:
            response = tracked_get(
                "alpha_vantage",
                "https://www.alphavantage.co/query",
                params={
                    "function": "GLOBAL_QUOTE",
                    "symbol": ticker,
                    "apikey": self.alpha_key,
                },
                timeout=10.0,
            )
            response.raise_for_status()
            data = response.json()
            quote = data.get("Global Quote", {})
            if not quote:
                return None
            price = self._as_float(quote.get("05. price"))
            previous = self._as_float(quote.get("08. previous close"))
            change_pct = self._as_float(quote.get("10. change percent", "").replace("%", ""))
            volume = self._as_int(quote.get("06. volume"))
            return MarketSnapshot(
                ticker=ticker,
                company_name=ticker,
                price=price,
                previous_close=previous,
                daily_change_pct=change_pct,
                volume=volume,
                avg_volume=None,
                market_cap=None,
            )
        except Exception as exc:
            LOGGER.debug("Alpha Vantage quote failed ticker=%s error=%s", ticker, exc)
            return None

    def _fetch_twelve_data(self, ticker: str) -> MarketSnapshot | None:
        """Twelve Data free tier — no API key required for basic endpoints."""
        try:
            response = tracked_get(
                "twelve_data",
                f"https://api.twelvedata.com/quote",
                params={"symbol": ticker, "apikey": "demo"},
                timeout=10.0,
            )
            response.raise_for_status()
            data = response.json()
            if data.get("status") == "error" or "code" in data:
                return None
            price = self._as_float(data.get("close"))
            previous = self._as_float(data.get("previous_close"))
            change_pct = self._as_float(data.get("percent_change"))
            volume = self._as_int(data.get("volume"))
            return MarketSnapshot(
                ticker=ticker,
                company_name=data.get("name") or ticker,
                price=price,
                previous_close=previous,
                daily_change_pct=change_pct,
                volume=volume,
                avg_volume=None,
                market_cap=None,
            )
        except Exception as exc:
            LOGGER.debug("Twelve Data quote failed ticker=%s error=%s", ticker, exc)
            return None

    def _fetch_yfinance(self, ticker: str) -> MarketSnapshot | None:
        try:
            stock = yf.Ticker(ticker)
            fast = getattr(stock, "fast_info", {}) or {}
            info = self._safe_info(stock)
            price = self._as_float(fast.get("last_price") or info.get("currentPrice"))
            previous_close = self._as_float(fast.get("previous_close") or info.get("previousClose"))
            volume = self._as_int(fast.get("last_volume") or info.get("volume"))
            avg_volume = self._as_int(info.get("averageVolume") or info.get("averageDailyVolume10Day"))
            market_cap = self._as_int(fast.get("market_cap") or info.get("marketCap"))
            change = None
            if price and previous_close:
                change = ((price - previous_close) / previous_close) * 100
            return MarketSnapshot(
                ticker=ticker,
                company_name=info.get("shortName") or info.get("longName") or ticker,
                price=price,
                previous_close=previous_close,
                daily_change_pct=change,
                volume=volume,
                avg_volume=avg_volume,
                market_cap=market_cap,
            )
        except Exception as exc:
            LOGGER.warning("yfinance fallback failed ticker=%s error=%s", ticker, exc)
            return None

    @staticmethod
    def _safe_info(stock: yf.Ticker) -> dict:
        try:
            return stock.info or {}
        except Exception as exc:
            LOGGER.debug("Could not fetch yfinance info: %s", exc)
            return {}

    @staticmethod
    def _as_float(value: object) -> float | None:
        try:
            return None if value is None else float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _as_int(value: object) -> int | None:
        try:
            return None if value is None else int(value)
        except (TypeError, ValueError):
            return None
