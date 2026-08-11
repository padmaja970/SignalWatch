"""Finnhub collector - per-ticker company news + general market news.

Free tier: 60 requests/minute. Fetches:
1. General market news (1 request)
2. Per-ticker company news for all known tickers (~35 requests)
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta

from stock_signal_scanner.collectors.http_tracker import tracked_get
from stock_signal_scanner.collectors.rss_news import Article
from stock_signal_scanner.config import CST

LOGGER = logging.getLogger(__name__)

BASE_NEWS_URL = "https://finnhub.io/api/v1/news"
COMPANY_NEWS_URL = "https://finnhub.io/api/v1/company-news"


class FinnhubCollector:
    def __init__(self, api_key: str, fetch_ticker_news: bool = True) -> None:
        self.api_key = api_key
        self.fetch_ticker_news = fetch_ticker_news

    def collect(self, known_tickers: list[str] | None = None) -> list[Article]:
        if not self.api_key:
            LOGGER.warning("Finnhub key not set, skipping")
            return []
        articles = self._collect_general()
        if self.fetch_ticker_news and known_tickers:
            articles.extend(self._collect_ticker_news(known_tickers))
        return articles

    def _collect_general(self) -> list[Article]:
        LOGGER.info("Fetching Finnhub general market news")
        try:
            response = tracked_get(
                "finnhub",
                BASE_NEWS_URL,
                params={"category": "general", "token": self.api_key},
                timeout=15.0,
            )
            response.raise_for_status()
            items = response.json()
            articles = [self._to_article(item, "general") for item in items]
            LOGGER.info("Fetched Finnhub general articles=%s", len(articles))
            return articles
        except Exception as exc:
            LOGGER.warning("Finnhub general news failed error=%s", exc)
            return []

    def _collect_ticker_news(self, tickers: list[str]) -> list[Article]:
        today = datetime.now(CST).strftime("%Y-%m-%d")
        three_days_ago = (datetime.now(CST) - timedelta(days=3)).strftime("%Y-%m-%d")
        articles: list[Article] = []
        for index, ticker in enumerate(tickers, 1):
            LOGGER.info(
                "Fetching Finnhub ticker=%s progress=%s/%s",
                ticker, index, len(tickers),
            )
            try:
                response = tracked_get(
                    "finnhub",
                    COMPANY_NEWS_URL,
                    params={
                        "symbol": ticker,
                        "from": three_days_ago,
                        "to": today,
                        "token": self.api_key,
                    },
                    timeout=15.0,
                )
                response.raise_for_status()
                items = response.json()
                batch = [self._to_article(item, f"ticker:{ticker}") for item in items[:20]]
                articles.extend(batch)
            except Exception as exc:
                LOGGER.warning("Finnhub ticker news failed ticker=%s error=%s", ticker, exc)
            time.sleep(0.2)
        LOGGER.info("Fetched Finnhub ticker news articles=%s", len(articles))
        return articles

    @staticmethod
    def _to_article(item: dict, category: str) -> Article:
        published = datetime.fromtimestamp(
            item.get("datetime", 0), tz=CST,
        ) if item.get("datetime") else datetime.now(CST)
        return Article(
            title=item.get("headline", "").strip(),
            url=item.get("url", "").strip(),
            source=item.get("source", "Finnhub"),
            published_at=published,
            summary=item.get("summary", "") or "",
            category=category,
        )
