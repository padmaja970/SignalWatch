# SignalWatch Architecture

## Pipeline

1. **Collect** — News from RSS, NewsAPI, Finnhub, Alpha Vantage
2. **Deduplicate** — URL normalization + title similarity (92% threshold)
3. **Classify** — Regex theme detection (11 themes)
4. **Map Tickers** — Direct mentions, company names, theme mappings
5. **Market Data** — Field-level provider merging (Milestone B)
6. **Score** — 7 components (news relevance, sources, momentum, volume, catalyst, policy, risk penalty). Max 10.0
7. **Rank** — Top N by score
8. **AI Verify** — Ollama local LLM (optional, .env toggle)
9. **Output** — SQLite + HTML report

## Market Data (Milestone B — field-level provider merging)

Providers return **partial snapshots** — each supplies only the fields it can.
The **field merger** resolves each field independently using a deterministic
precedence policy. Every non-null field records its source, observation time,
and quality label.

### Provider precedence

| Field            | Order (highest priority first)                          |
|------------------|---------------------------------------------------------|
| company_name     | Finnhub → Marketstack → Alpha Vantage → yfinance        |
| price            | Finnhub → Marketstack → Alpha Vantage → yfinance        |
| previous_close   | Finnhub → Marketstack → Alpha Vantage → yfinance        |
| volume           | Marketstack → Alpha Vantage → yfinance → Finnhub        |
| avg_volume_20d   | yfinance → Finnhub → Marketstack                         |
| market_cap       | Finnhub → Marketstack → yfinance                        |

### Key types

- `FieldValue` — single field with value, provider, observed_at, quality
- `PartialMarketSnapshot` — per-provider partial result
- `MergedSnapshot` — merged result with per-field provenance
- `MarketDataProvider` — Protocol every provider implements

### Quality labels

- `verified` — cross-checked across providers
- `normal` — single-provider, within freshness window
- `stale` — present but older than `MARKET_DATA_MAX_AGE_SECONDS`
- `missing` — no provider supplied this field
- `invalid` — provider returned a bad value

## Schema Migrations (Milestone A)

The database uses an ordered migration runner (`storage/migrations.py`)
that tracks applied versions via `PRAGMA user_version`. Each migration is:
- Ordered (contiguous from 1)
- Idempotent when practical
- Transactional
- Covered by upgrade tests

## Clock Utility (Milestone A)

All new code uses `clock.py` for timestamps:
- `utc_now()` — timezone-aware UTC
- `new_run_id()` — sortable, collision-resistant UTC run ID
- `to_cst()` — convert to America/Chicago for display only

## Data Sources

| Source | What | Rate Limit |
|--------|------|-----------|
| Google News RSS | Headlines | Unofficial |
| NewsAPI | Premium outlet news | 100/day |
| Finnhub | Market news + quotes | 60/min |
| Alpha Vantage | News + quotes | 25/day |
| Marketstack | Quotes + volume (Milestone B) | Tier-based |
| yfinance | Fallback quotes + volume | Often 429s |

## Schedule

Scans at 8:40, 10:40, 12:40, 14:40 CST daily + 16:00 accuracy review.

## Key Files

- `stock_signal_scanner/main.py` — Entry point
- `stock_signal_scanner/clock.py` — UTC clock + run-ID utilities
- `stock_signal_scanner/collectors/base.py` — Provider protocol + types
- `stock_signal_scanner/collectors/field_merger.py` — Field-level merge logic
- `stock_signal_scanner/collectors/providers/` — Individual provider adapters
- `stock_signal_scanner/collectors/market_data.py` — Backward-compatible collector
- `stock_signal_scanner/storage/migrations.py` — Schema migration runner
- `stock_signal_scanner/analysis/` — Scoring + AI verification
- `stock_signal_scanner/notifiers/` — HTML + accuracy reports
