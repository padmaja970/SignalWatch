# SignalWatch

Research watchlist generator. Does **not** trade or give buy/sell advice.

## Commands

- `signalwatch run-once` — Single scan
- `signalwatch scheduler` — Runs at 7/9/11/13/15/17/19 CST daily
- `signalwatch backtest --date YYYY-MM-DD` — Backtest mode

## Setup

```powershell
cd D:\SignalWatch
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
```

## Requirements

- Python 3.12+
- Ollama running on `localhost:11434` (for AI verification)
- `.env` with API keys (Finnhub, Alpha Vantage, NewsAPI)

## Key Files

- `logs/log_YYYY-MM-DD.log` — Daily logs
- `logs/watchlist_YYYY-MM-DD.html` — Daily HTML report
- `stock_signal_scanner.db` — SQLite database

## Config

Edit `.env`:

- `TOP_N` — Number of signals (default: 50)
- `AI_ENABLED` — Local AI verification (default: true)
- `NEWS_SOURCES` — Priority: newsapi,finnhub,alpha_vantage,rss

## Tests

```powershell
python -m pytest tests/
```

## VS Code Debug

`.vscode/launch.json` has configs: Run Once, Scheduler, Pytest.

## Safety

- No brokerage APIs
- No automatic trades
- Not financial advice
