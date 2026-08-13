"""Market-data collector with field-level provider merging.

Providers are configured by the user via ``MARKET_DATA_PROVIDERS``. Each
provider is tried for every ticker, and results are merged at the field
level using a deterministic precedence policy.

The collector calculates ``avg_volume_20d`` from completed daily bars.
A provider-reported average is retained only as a fallback when no provider
can supply at least ten valid completed sessions.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import date, timedelta
from datetime import time as dt_time

from stock_signal_scanner.clock import utc_now
from stock_signal_scanner.collectors.base import (
    FieldValue,
    MarketBar,
    MarketDataProvider,
    PartialMarketSnapshot,
)
from stock_signal_scanner.collectors.field_merger import (
    FieldMerger,
    MergedSnapshot,
    calculate_avg_volume,
    valid_volume_session_count,
)
from stock_signal_scanner.collectors.providers.alpha_vantage import AlphaVantageProvider
from stock_signal_scanner.collectors.providers.finnhub import FinnhubProvider
from stock_signal_scanner.collectors.providers.marketstack import MarketstackProvider
from stock_signal_scanner.collectors.providers.twelve_data import TwelveDataProvider
from stock_signal_scanner.collectors.providers.yfinance import YFinanceProvider
from stock_signal_scanner.config import settings

LOGGER = logging.getLogger(__name__)

# Fields the collector considers "required" for a complete snapshot
REQUIRED_FIELDS = (
    "price", "previous_close", "volume", "market_cap", "company_name",
)


class MarketDataCollector:
    """Fetch market data using field-level provider merging.

    Providers are instantiated based on the ``MARKET_DATA_PROVIDERS``
    setting, parsed into an ordered list. Only the selected providers
    are tried — if a provider is not in the list, it is never queried.
    """

    def __init__(
        self,
        delay_seconds: float = 0.25,
        providers: list[MarketDataProvider] | None = None,
    ) -> None:
        self.delay_seconds = delay_seconds
        self._providers = providers if providers is not None else self._build_providers()
        provider_order = [provider.name for provider in self._providers]
        precedence = {
            field: provider_order.copy()
            for field in ("company_name", "price", "previous_close", "volume", "market_cap")
        }
        precedence["avg_volume_20d"] = ["calculated", *provider_order]
        self._merger = FieldMerger(
            precedence=precedence,
            max_age_seconds=settings.market_data_max_age_seconds,
        )
        self._bars_by_ticker: dict[str, tuple[str, list[MarketBar]]] = {}

    @property
    def collected_bars(self) -> dict[str, tuple[str, list[MarketBar]]]:
        """Bars fetched during this collector run, including their provider."""
        return dict(self._bars_by_ticker)

    def _build_providers(self) -> list[MarketDataProvider]:
        """Instantiate only the providers listed in MARKET_DATA_PROVIDERS."""
        providers: list[MarketDataProvider] = []
        for name in settings.provider_list:
            if name == "finnhub":
                providers.append(FinnhubProvider(settings.finnhub_api_key, self.delay_seconds))
            elif name == "marketstack":
                providers.append(MarketstackProvider(settings.marketstack_api_key))
            elif name == "alpha_vantage":
                providers.append(AlphaVantageProvider(settings.alpha_vantage_key))
            elif name == "twelve_data":
                providers.append(TwelveDataProvider(os.getenv("TWELVE_DATA_API_KEY", "")))
            elif name == "yfinance":
                providers.append(YFinanceProvider())
        return providers

    def fetch_many(self, tickers: set[str]) -> dict[str, MergedSnapshot]:
        """Fetch market data for multiple tickers with field-level merging."""
        ticker_list = sorted(tickers)
        LOGGER.info("Fetching market data tickers=%s providers=%s", len(ticker_list), settings.provider_list)

        # Pre-fetch Finnhub profiles for batch efficiency
        finnhub_provider = next(
            (p for p in self._providers if isinstance(p, FinnhubProvider)), None
        )
        if finnhub_provider:
            finnhub_provider.prefetch_profiles(ticker_list)

        snapshots: dict[str, MergedSnapshot] = {}
        for index, ticker in enumerate(ticker_list, start=1):
            LOGGER.info("Fetching market data ticker=%s progress=%s/%s", ticker, index, len(ticker_list))
            snapshot = self.fetch(ticker)
            if snapshot:
                snapshots[ticker] = snapshot
            time.sleep(self.delay_seconds)
        self._log_completeness(snapshots)
        return snapshots

    def fetch(self, ticker: str) -> MergedSnapshot | None:
        """Fetch a single ticker, merging fields from all providers.

        Short-circuits: stops querying providers once all required fields
        are filled. If no snapshot provider supplied ``avg_volume_20d``,
        fetches daily bars and calculates it.
        """
        partials: list[PartialMarketSnapshot] = []

        queried_provider_count = 0
        for provider in self._providers:
            queried_provider_count += 1
            partial = provider.fetch_snapshot(ticker)
            if partial is not None:
                partials.append(partial)

            # Short-circuit: stop if all required fields are filled
            if self._all_required_filled(partials):
                break

        # Calculated completed-session volume is authoritative. A provider-
        # reported average remains available only as a fallback.
        bar_result = self._fetch_daily_bars(ticker)
        if bar_result is not None:
            bar_provider, bars = bar_result
            self._bars_by_ticker[ticker] = (bar_provider, bars)
            if bars:
                completed_through = self._completed_through()
                avg_vol = calculate_avg_volume(
                    bars,
                    sessions=settings.average_volume_sessions,
                    min_sessions=10,
                    completed_through=completed_through,
                )
                if avg_vol is not None:
                    now = utc_now()
                    valid_sessions = valid_volume_session_count(bars, completed_through)
                    quality = (
                        "normal"
                        if valid_sessions >= settings.average_volume_sessions
                        else "degraded"
                    )
                    partials.append(PartialMarketSnapshot(
                        ticker=ticker,
                        provider="calculated",
                        avg_volume_20d=FieldValue(
                            value=avg_vol, provider="calculated",
                            observed_at=now, quality=quality,
                        ),
                    ))

        # If calculation was unavailable, continue through lower-priority
        # snapshot providers until a reported average is found.
        if not any(p.avg_volume_20d is not None for p in partials):
            for provider in self._providers[queried_provider_count:]:
                partial = provider.fetch_snapshot(ticker)
                if partial is not None:
                    partials.append(partial)
                    if partial.avg_volume_20d is not None:
                        break

        if not partials:
            return None

        now = utc_now()
        return self._merger.merge(ticker, partials, now=now, session=self._session(now))

    def _fetch_daily_bars(self, ticker: str) -> tuple[str, list[MarketBar]] | None:
        """Fetch daily bars from the first provider with enough valid sessions."""
        end = utc_now().date()
        start = end - timedelta(days=settings.market_history_lookback_days)
        completed_through = self._completed_through()
        for provider in self._providers:
            bars = provider.fetch_daily_bars(ticker, start, end)
            if valid_volume_session_count(bars, completed_through) >= 10:
                return provider.name, bars
        return None

    @staticmethod
    def _completed_through() -> date:
        """Return the latest date whose regular US session has completed."""
        from stock_signal_scanner.config import CST

        local_now = utc_now().astimezone(CST)
        if local_now.weekday() < 5 and local_now.time() >= dt_time(15, 0):
            return local_now.date()
        return local_now.date() - timedelta(days=1)

    @staticmethod
    def _session(now) -> str:
        """Classify the current US market session for snapshot metadata."""
        from stock_signal_scanner.config import CST

        local = now.astimezone(CST)
        if local.weekday() >= 5:
            return "closed"
        current = local.time()
        if current < dt_time(8, 30):
            return "premarket"
        if current < dt_time(15, 0):
            return "regular"
        if current < dt_time(19, 0):
            return "afterhours"
        return "closed"

    @staticmethod
    def _all_required_filled(partials: list[PartialMarketSnapshot]) -> bool:
        """Check if all required fields have a value across all partials."""
        for field_name in REQUIRED_FIELDS:
            found = False
            for partial in partials:
                fv = getattr(partial, field_name, None)
                if fv is not None and fv.value is not None:
                    found = True
                    break
            if not found:
                return False
        return True

    @staticmethod
    def _log_completeness(snapshots: dict[str, MergedSnapshot]) -> None:
        """Log completeness counts for each field across all snapshots."""
        if not snapshots:
            LOGGER.info("Market data: no snapshots returned")
            return

        fields = REQUIRED_FIELDS + ("avg_volume_20d", "daily_change_pct")
        counts: dict[str, int] = {f: 0 for f in fields}
        stale_count = 0
        missing_count = 0
        total = len(snapshots)

        for snapshot in snapshots.values():
            for field_name in fields:
                fv = getattr(snapshot, field_name, None)
                if fv is not None and fv.value is not None:
                    counts[field_name] += 1
                if fv is not None and fv.quality == "stale":
                    stale_count += 1
                if fv is not None and fv.quality == "missing":
                    missing_count += 1

        parts = [f"{f}={counts[f]}/{total}" for f in fields]
        rel_vol_count = sum(1 for s in snapshots.values() if s.relative_volume is not None)
        LOGGER.info(
            "Market data completeness: %s | relative_volume=%s/%s | stale=%s missing=%s",
            ", ".join(parts), rel_vol_count, total, stale_count, missing_count,
        )
