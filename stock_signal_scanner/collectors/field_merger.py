"""Deterministic field-level merger for partial market snapshots.

Given multiple ``PartialMarketSnapshot`` objects (one per provider), the
merger resolves each field independently using a configurable precedence
policy.  A higher-priority provider's valid field is never overwritten by
a lower-priority one.

Default precedence (configurable via constructor):

    company_name       Finnhub → Marketstack → Alpha Vantage → yfinance
    price              Finnhub → Marketstack → Alpha Vantage → yfinance
    previous_close     Finnhub → Marketstack → Alpha Vantage → yfinance
    volume             Marketstack → Alpha Vantage → yfinance
    avg_volume_20d     calculated from daily bars → yfinance
    market_cap         Finnhub → Marketstack → yfinance

Rules:
    * Preserve valid higher-priority fields.
    * Skip invalid (zero/negative) values.
    * Mark stale fields.
    * Derive daily_change_pct only when price and previous_close are valid.
    * Record a provider for every non-null resolved field.
    * Stop querying when all required fields are filled.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from stock_signal_scanner.collectors.base import (
    QUALITY_STALE,
    FieldValue,
    MarketBar,
    PartialMarketSnapshot,
)

LOGGER = logging.getLogger(__name__)

# Field names in PartialMarketSnapshot that the merger resolves
MERGEABLE_FIELDS = (
    "company_name",
    "price",
    "previous_close",
    "volume",
    "avg_volume_20d",
    "market_cap",
)


@dataclass(frozen=True)
class MergedSnapshot:
    """The result of merging multiple partial snapshots."""
    ticker: str
    company_name: FieldValue
    price: FieldValue
    previous_close: FieldValue
    daily_change_pct: FieldValue
    volume: FieldValue
    avg_volume_20d: FieldValue
    market_cap: FieldValue
    session: str = "unknown"

    @property
    def observed_at(self) -> datetime | None:
        """Latest observation time among the fields used by the snapshot."""
        observed = [
            getattr(self, name).observed_at
            for name in MERGEABLE_FIELDS + ("daily_change_pct",)
            if getattr(self, name).observed_at is not None
        ]
        return max(observed) if observed else None

    @property
    def relative_volume(self) -> float | None:
        vol = self.volume.value
        avg = self.avg_volume_20d.value
        if vol is None or not avg:
            return None
        return float(vol) / float(avg)

    def to_dict(self) -> dict:
        """Serialise for database storage."""
        return {
            "ticker": self.ticker,
            "company_name": self.company_name.value,
            "price": self.price.value,
            "previous_close": self.previous_close.value,
            "daily_change_pct": self.daily_change_pct.value,
            "volume": self.volume.value,
            "avg_volume_20d": self.avg_volume_20d.value,
            "relative_volume": self.relative_volume,
            "market_cap": self.market_cap.value,
            "observed_at": self.observed_at.isoformat() if self.observed_at else None,
            "session": self.session,
            "field_sources": {
                name: getattr(self, name).provider
                for name in MERGEABLE_FIELDS + ("daily_change_pct",)
                if getattr(self, name).value is not None
            },
            "quality": {
                name: getattr(self, name).quality
                for name in MERGEABLE_FIELDS + ("daily_change_pct",)
            },
            "field_observed_at": {
                name: getattr(self, name).observed_at.isoformat()
                for name in MERGEABLE_FIELDS + ("daily_change_pct",)
                if getattr(self, name).observed_at is not None
            },
        }


def _default_precedence() -> dict[str, list[str]]:
    """Provider order per field, highest priority first."""
    return {
        "company_name": ["finnhub", "marketstack", "alpha_vantage", "yfinance"],
        "price": ["finnhub", "marketstack", "alpha_vantage", "yfinance"],
        "previous_close": ["finnhub", "marketstack", "alpha_vantage", "yfinance"],
        "volume": ["marketstack", "alpha_vantage", "yfinance", "finnhub"],
        "avg_volume_20d": ["calculated", "yfinance", "finnhub", "marketstack"],
        "market_cap": ["finnhub", "marketstack", "yfinance"],
    }


QUALITY_RANK: dict[str, int] = {
    "verified": 0,
    "normal": 1,
    "degraded": 2,
    "stale": 3,
    "missing": 4,
    "invalid": 5,
}


def _worst_quality(a: str, b: str) -> str:
    """Return the worse of two quality labels."""
    return a if QUALITY_RANK.get(a, 99) >= QUALITY_RANK.get(b, 99) else b


def _empty_field() -> FieldValue:
    """A missing field sentinel."""
    return FieldValue(value=None, provider=None, observed_at=None, quality="missing")


class FieldMerger:
    """Merges partial snapshots from multiple providers by field precedence."""

    def __init__(
        self,
        precedence: dict[str, list[str]] | None = None,
        max_age_seconds: int = 900,
    ) -> None:
        self._precedence = precedence or _default_precedence()
        self._max_age = timedelta(seconds=max_age_seconds)

    def merge(
        self,
        ticker: str,
        partials: list[PartialMarketSnapshot],
        now: datetime | None = None,
        session: str = "unknown",
    ) -> MergedSnapshot:
        """Merge partial snapshots into a single MergedSnapshot.

        ``partials`` should be ordered by provider priority (highest first),
        but the merger uses the precedence map for each field independently.
        """
        from stock_signal_scanner.clock import utc_now
        now = now or utc_now()

        resolved: dict[str, FieldValue] = {}
        for field_name in MERGEABLE_FIELDS:
            resolved[field_name] = self._resolve_field(
                field_name, partials, now
            )

        # Derive daily_change_pct from price and previous_close.
        # Quality is the worst of the two input qualities.
        price_fv = resolved["price"]
        prev_fv = resolved["previous_close"]
        if (
            price_fv.value is not None
            and prev_fv.value is not None
            and float(prev_fv.value) != 0
        ):
            change = (float(price_fv.value) / float(prev_fv.value) - 1.0) * 100.0
            change_quality = _worst_quality(price_fv.quality, prev_fv.quality)
            daily_change = FieldValue(
                value=change,
                provider=f"{price_fv.provider}+{prev_fv.provider}",
                observed_at=price_fv.observed_at,
                quality=change_quality,
            )
        else:
            daily_change = _empty_field()

        return MergedSnapshot(
            ticker=ticker,
            company_name=resolved["company_name"],
            price=resolved["price"],
            previous_close=resolved["previous_close"],
            daily_change_pct=daily_change,
            volume=resolved["volume"],
            avg_volume_20d=resolved["avg_volume_20d"],
            market_cap=resolved["market_cap"],
            session=session,
        )

    def _resolve_field(
        self,
        field_name: str,
        partials: list[PartialMarketSnapshot],
        now: datetime,
    ) -> FieldValue:
        """Pick the highest-priority non-null value for a single field.

        Only providers in the precedence list are considered. If none
        of them supplied this field, it stays missing.
        """
        provider_order = self._precedence.get(field_name, [])

        # Build a map: provider_name -> FieldValue
        by_provider: dict[str, FieldValue] = {}
        for partial in partials:
            fv = getattr(partial, field_name, None)
            if fv is not None and fv.value is not None:
                by_provider[partial.provider] = fv

        # Walk precedence order — first match wins
        for provider in provider_order:
            if provider in by_provider:
                fv = by_provider[provider]
                if fv.observed_at and (now - fv.observed_at) > self._max_age:
                    return FieldValue(
                        value=fv.value,
                        provider=fv.provider,
                        observed_at=fv.observed_at,
                        quality=QUALITY_STALE,
                    )
                return fv

        return _empty_field()


def calculate_avg_volume(
    bars: list[MarketBar],
    sessions: int = 20,
    min_sessions: int = 10,
    completed_through: date | None = None,
) -> int | None:
    """Calculate 20-session average volume from daily bars.

    Rules:
    * Exclude the current incomplete session (most recent bar if it's today).
    * Exclude bars with null or non-positive volume.
    * Require at least ``min_sessions`` valid sessions.
    * Use the most recent ``sessions`` valid completed sessions.
    """
    from stock_signal_scanner.clock import utc_now

    cutoff = completed_through or (utc_now().date() - timedelta(days=1))

    valid_bars = [
        bar
        for bar in sorted(bars, key=lambda b: b.bar_date, reverse=True)
        if bar.bar_date <= cutoff
        and bar.volume is not None
        and bar.volume > 0
    ]

    if len(valid_bars) < min_sessions:
        LOGGER.warning(
            "Insufficient valid bars for avg volume: %s (min=%s)",
            len(valid_bars), min_sessions,
        )
        return None

    recent = valid_bars[:sessions]
    volumes = [bar.volume for bar in recent if bar.volume is not None]
    return int(sum(volumes) / len(volumes)) if volumes else None


def valid_volume_session_count(
    bars: list[MarketBar],
    completed_through: date,
) -> int:
    """Count completed bars that contain a valid volume value."""
    return sum(
        1
        for bar in bars
        if bar.bar_date <= completed_through
        and bar.volume is not None
        and bar.volume > 0
    )
