"""Alpha Vantage collector - news with pre-computed sentiment scores.

Free tier: 25 requests/day. One request per run returns ~50 articles,
each with sentiment label, sentiment score, and per-ticker relevance.
"""

from __future__ import annotations

import logging
from datetime import datetime

from stock_signal_scanner.collectors.http_tracker import tracked_get
from stock_signal_scanner.collectors.rss_news import Article
from stock_signal_scanner.config import CST

LOGGER = logging.getLogger(__name__)

BASE_URL = "https://www.alphavantage.co/query"


class AlphaVantageCollector:
    def __init__(self, api_key: str, limit: int = 50) -> None:
        self.api_key = api_key
        self.limit = limit

    def collect(self) -> list[Article]:
        if not self.api_key:
            LOGGER.warning("Alpha Vantage key not set, skipping")
            return []
        LOGGER.info("Fetching Alpha Vantage news sentiment feed")
        try:
            response = tracked_get(
                "alpha_vantage",
                BASE_URL,
                params={
                    "function": "NEWS_SENTIMENT",
                    "apikey": self.api_key,
                },
                timeout=20.0,
            )
            response.raise_for_status()
            data = response.json()
            feed = data.get("feed", [])[:self.limit]
            articles = [self._to_article(item) for item in feed]
            LOGGER.info("Fetched Alpha Vantage articles=%s", len(articles))
            return articles
        except Exception as exc:
            LOGGER.warning("Alpha Vantage fetch failed error=%s", exc)
            return []

    @staticmethod
    def _to_article(item: dict) -> Article:
        published = datetime.now(CST)
        raw_time = item.get("time_published", "")
        if raw_time:
            try:
                published = datetime.strptime(raw_time, "%Y%m%dT%H%M%S").replace(
                    tzinfo=CST,
                )
            except ValueError:
                pass

        # Enrich summary with sentiment data
        summary = item.get("summary", "") or ""
        sentiment_label = item.get("overall_sentiment_label", "")
        sentiment_score = item.get("overall_sentiment_score", "")
        if sentiment_label:
            summary = f"[Sentiment: {sentiment_label} ({sentiment_score})] {summary}"

        # Extract tickers mentioned
        ticker_sentiments = item.get("ticker_sentiment", [])
        if ticker_sentiments:
            tickers = [ts.get("ticker", "") for ts in ticker_sentiments[:5]]
            summary = f"{summary} [Tickers: {', '.join(tickers)}]"

        return Article(
            title=item.get("title", "").strip(),
            url=item.get("url", "").strip(),
            source=item.get("source", "Alpha Vantage"),
            published_at=published,
            summary=summary,
            category="alpha_vantage",
        )
