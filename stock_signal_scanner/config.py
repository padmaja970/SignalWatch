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


KNOWN_MARKET_PROVIDERS = {"finnhub", "marketstack", "alpha_vantage", "twelve_data", "yfinance"}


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

    # Market data providers (Milestone B)
    marketstack_api_key: str = os.getenv("MARKETSTACK_API_KEY", "")
    marketstack_enabled: bool = _bool("MARKETSTACK_ENABLED", False)
    market_data_providers: str = os.getenv("MARKET_DATA_PROVIDERS", "finnhub,alpha_vantage,yfinance")
    market_history_lookback_days: int = _int("MARKET_HISTORY_LOOKBACK_DAYS", 35)
    average_volume_sessions: int = _int("AVERAGE_VOLUME_SESSIONS", 20)
    market_data_max_age_seconds: int = _int("MARKET_DATA_MAX_AGE_SECONDS", 900)

    @property
    def provider_list(self) -> list[str]:
        """Parse MARKET_DATA_PROVIDERS into an ordered list."""
        return [p.strip() for p in self.market_data_providers.split(",") if p.strip()]

    def validate(self) -> None:
        """Validate configuration at startup. Raises ValueError on invalid config."""
        errors: list[str] = []

        # Check provider names
        for provider in self.provider_list:
            if provider not in KNOWN_MARKET_PROVIDERS:
                errors.append(f"Unknown market-data provider '{provider}'. Known: {sorted(KNOWN_MARKET_PROVIDERS)}")

        # Check enabled providers have required config
        for provider in self.provider_list:
            if provider == "finnhub" and not self.finnhub_api_key:
                errors.append("Provider 'finnhub' is enabled but FINNHUB_API_KEY is not set")
            if provider == "alpha_vantage" and not self.alpha_vantage_key:
                errors.append("Provider 'alpha_vantage' is enabled but ALPHA_VANTAGE_KEY is not set")
            if provider == "marketstack" and not self.marketstack_api_key:
                errors.append("Provider 'marketstack' is enabled but MARKETSTACK_API_KEY is not set")
            if provider == "twelve_data" and not os.getenv("TWELVE_DATA_API_KEY", ""):
                errors.append("Provider 'twelve_data' is enabled but TWELVE_DATA_API_KEY is not set")

        # Check numeric ranges
        if self.market_history_lookback_days <= 0:
            errors.append(f"MARKET_HISTORY_LOOKBACK_DAYS must be positive, got {self.market_history_lookback_days}")
        if self.average_volume_sessions <= 0:
            errors.append(f"AVERAGE_VOLUME_SESSIONS must be positive, got {self.average_volume_sessions}")
        if self.market_data_max_age_seconds <= 0:
            errors.append(f"MARKET_DATA_MAX_AGE_SECONDS must be positive, got {self.market_data_max_age_seconds}")

        if errors:
            raise ValueError("Configuration validation failed:\n  - " + "\n  - ".join(errors))

    def ensure_paths(self) -> None:
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        (PROJECT_ROOT / "logs").mkdir(parents=True, exist_ok=True)


settings = Settings()
