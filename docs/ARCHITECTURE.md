# SignalWatch Architecture

## Pipeline

1. **Collect** — News from RSS, NewsAPI, Finnhub, Alpha Vantage
2. **Deduplicate** — URL normalization + title similarity (92% threshold)
3. **Classify** — Regex theme detection (11 themes)
4. **Map Tickers** — Direct mentions, company names, theme mappings
5. **Score** — 7 components (news relevance, sources, momentum, volume, catalyst, policy, risk penalty). Max 10.0
6. **Rank** — Top N by score
7. **AI Verify** — Ollama local LLM (optional, .env toggle)
8. **Output** — SQLite + HTML report

## Data Sources

| Source | What | Rate Limit |
|--------|------|-----------|
| Google News RSS | Headlines | Unofficial |
| NewsAPI | Premium outlet news | 100/day |
| Finnhub | Market news + quotes | 60/min |
| Alpha Vantage | News + quotes | 25/day |
| yfinance | Fallback quotes | Often 429s |

## Market Data Priority

Finnhub → Alpha Vantage → Twelve Data → yfinance

## Schedule

7 runs/day: 07:00, 09:00, 11:00, 13:00, 15:00, 17:00, 19:00 CST

## Key Files

- `stock_signal_scanner/main.py` — Entry point
- `stock_signal_scanner/collectors/` — News + market data
- `stock_signal_scanner/analysis/` — Scoring + AI verification
- `stock_signal_scanner/notifiers/html_reporter.py` — HTML output
- `stock_signal_scanner/storage/database.py` — SQLite
