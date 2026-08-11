from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

# Project root is one level up from the package directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# US Central Time (handles CST/CDT automatically)
CST = ZoneInfo("America/Chicago")


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    top_n: int = _int("TOP_N", 10)
    min_market_cap: int = _int("MIN_MARKET_CAP", 300_000_000)
    min_avg_volume: int = _int("MIN_AVG_VOLUME", 500_000)
    database_path: str = os.getenv("DATABASE_PATH", str(PROJECT_ROOT / "stock_signal_scanner.db"))
    allow_penny_stocks: bool = _bool("ALLOW_PENNY_STOCKS", False)

    ai_enabled: bool = _bool("AI_ENABLED", False)
    ai_base_url: str = os.getenv("AI_BASE_URL", "http://localhost:11434/api/chat")
    ai_model: str = os.getenv("AI_MODEL", "qwen2.5-coder")
    ai_timeout_seconds: float = _float("AI_TIMEOUT_SECONDS", 45.0)
    ai_max_signals: int = _int("AI_MAX_SIGNALS", 10)

    news_sources: str = os.getenv("NEWS_SOURCES", "newsapi,finnhub,alpha_vantage,rss")
    newsapi_key: str = os.getenv("NEWSAPI_KEY", "")
    newsapi_domains: str = os.getenv("NEWSAPI_DOMAINS", "reuters.com,bloomberg.com,cnbc.com,wsj.com,ft.com,marketwatch.com")
    newsapi_page_size: int = _int("NEWSAPI_PAGE_SIZE", 50)
    finnhub_api_key: str = os.getenv("FINNHUB_API_KEY", "")
    finnhub_ticker_news: bool = _bool("FINNHUB_TICKER_NEWS", True)
    alpha_vantage_key: str = os.getenv("ALPHA_VANTAGE_KEY", "")
    alpha_vantage_news_limit: int = _int("ALPHA_VANTAGE_NEWS_LIMIT", 50)

    def ensure_paths(self) -> None:
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        (PROJECT_ROOT / "logs").mkdir(parents=True, exist_ok=True)


settings = Settings()
