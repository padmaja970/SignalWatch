"""Provider protocol and shared market-data types.

Every market-data provider returns a ``PartialMarketSnapshot`` where each
field may be present or absent.  The field merger (``field_merger.py``)
combines partials from multiple providers into a single complete snapshot
with per-field provenance.

Key design principles:

* **Partial snapshots are normal.**  No single provider supplies every field.
* **Every non-null field records its source and observation time.**
* **Invalid values (zero/negative price, negative volume) are rejected** at
  the provider level, not the merger level.
* **The merger respects deterministic precedence** — a higher-priority
  provider's valid field is never overwritten by a lower-priority one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol, runtime_checkable

# Quality labels for individual fields
QUALITY_VERIFIED = "verified"      # cross-checked across providers
QUALITY_NORMAL = "normal"          # single-provider, within freshness window
QUALITY_STALE = "stale"            # present but older than max_age
QUALITY_MISSING = "missing"        # no provider supplied this field
QUALITY_INVALID = "invalid"        # provider returned a bad value
QUALITY_DEGRADED = "degraded"      # observation time unavailable, freshness unknown


@dataclass(frozen=True)
class FieldValue:
    """A single market field with provider provenance."""
    value: float | int | str | None
    provider: str | None
    observed_at: datetime | None
    quality: str  # one of the QUALITY_* constants


@dataclass(frozen=True)
class PartialMarketSnapshot:
    """A market snapshot where every field may be missing.

    Each field is a ``FieldValue`` (or ``None`` if the provider did not
    supply it).  The field merger walks a list of these and picks the
    highest-priority non-null value per field.
    """
    ticker: str
    provider: str
    company_name: FieldValue | None = None
    price: FieldValue | None = None
    previous_close: FieldValue | None = None
    daily_change_pct: FieldValue | None = None
    volume: FieldValue | None = None
    avg_volume_20d: FieldValue | None = None
    market_cap: FieldValue | None = None

    def non_null_fields(self) -> dict[str, FieldValue]:
        """Return {field_name: FieldValue} for all fields that have a value."""
        result: dict[str, FieldValue] = {}
        for name in (
            "company_name", "price", "previous_close", "daily_change_pct",
            "volume", "avg_volume_20d", "market_cap",
        ):
            fv = getattr(self, name)
            if fv is not None and fv.value is not None:
                result[name] = fv
        return result


@dataclass(frozen=True)
class MarketBar:
    """A single daily bar (OHLCV)."""
    bar_date: date
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: int | None
    adjusted_close: float | None = None


@runtime_checkable
class MarketDataProvider(Protocol):
    """Protocol every market-data provider must implement."""

    name: str

    def fetch_snapshot(self, ticker: str) -> PartialMarketSnapshot | None: ...

    def fetch_daily_bars(
        self, ticker: str, start: date, end: date
    ) -> list[MarketBar]: ...


def make_field(
    value: float | int | str | None,
    provider: str,
    quality: str = QUALITY_NORMAL,
    observed_at: datetime | None = None,
) -> FieldValue | None:
    """Convenience constructor — returns None for falsy values."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and value <= 0:
        return None
    from stock_signal_scanner.clock import utc_now
    return FieldValue(
        value=value,
        provider=provider,
        observed_at=observed_at or utc_now(),
        quality=quality,
    )
