"""NewsAPI collector - fetches news from 80,000+ outlets.

Prioritises premium financial outlets (Reuters, Bloomberg, WSJ, etc.)
via domain filtering. Free tier: 100 requests/day.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta

from stock_signal_scanner.collectors.http_tracker import tracked_get
from stock_signal_scanner.collectors.rss_news import Article
from stock_signal_scanner.config import CST

LOGGER = logging.getLogger(__name__)

BASE_URL = "https://newsapi.org/v2/everything"

# One broad query per category (5 queries/run, well within 100/day)
QUERIES: dict[str, str] = {
    "ai": "AI chips OR Nvidia OR data center",
    "policy": "tariffs OR Iran oil OR defense stocks",
    "medical": "FDA approval OR clinical trial biotech",
    "macro": "Federal Reserve OR oil prices OR inflation",
    "earnings": "earnings beat OR guidance raised",
}


class NewsApiCollector:
    def __init__(self, api_key: str, domains: str, page_size: int = 50) -> None:
        self.api_key = api_key
        self.domains = domains
        self.page_size = page_size

    def collect(self) -> list[Article]:
        if not self.api_key:
            LOGGER.warning("NewsAPI key not set, skipping")
            return []
        articles: list[Article] = []
        for category, query in QUERIES.items():
            LOGGER.info("Fetching NewsAPI category=%s query=%r", category, query)
            try:
                batch = self._fetch(query, category)
                articles.extend(batch)
                LOGGER.info("Fetched NewsAPI category=%s articles=%s", category, len(batch))
            except Exception as exc:
                LOGGER.warning("NewsAPI fetch failed category=%s error=%s", category, exc)
            time.sleep(0.5)
        return articles

    def _fetch(self, query: str, category: str) -> list[Article]:
        from_date = (datetime.now(CST) - timedelta(days=3)).strftime("%Y-%m-%d")
        params = {
            "apiKey": self.api_key,
            "q": query,
            "from": from_date,
            "sortBy": "relevancy",
            "pageSize": str(self.page_size),
            "language": "en",
        }
        if self.domains:
            params["domains"] = self.domains
        response = tracked_get("newsapi", BASE_URL, params=params, timeout=15.0)
        response.raise_for_status()
        data = response.json()
        if data.get("status") != "ok":
            raise RuntimeError(f"NewsAPI error: {data.get('message', 'unknown')}")
        return [self._to_article(item, category) for item in data.get("articles", [])]

    @staticmethod
    def _to_article(item: dict, category: str) -> Article:
        published = datetime.fromisoformat(
            item.get("publishedAt", "").replace("Z", "+00:00")
        ) if item.get("publishedAt") else datetime.now(CST)
        source_name = item.get("source", {}).get("name", "NewsAPI")
        return Article(
            title=item.get("title", "").strip(),
            url=item.get("url", "").strip(),
            source=source_name,
            published_at=published,
            summary=item.get("description", "") or "",
            category=category,
        )
