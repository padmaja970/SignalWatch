from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import feedparser

from stock_signal_scanner.collectors.http_tracker import tracked_get
from stock_signal_scanner.config import CST

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Article:
    title: str
    url: str
    source: str
    published_at: datetime
    summary: str = ""
    category: str = "general"

    @property
    def text(self) -> str:
        return f"{self.title} {self.summary}".strip()


KEYWORDS_BY_CATEGORY: dict[str, list[str]] = {
    "ai": [
        "AI chips", "data centers", "GPUs", "cloud AI", "enterprise AI",
        "Nvidia", "AMD", "Palantir", "Arista", "Broadcom", "Microsoft AI",
        "Amazon AI", "Google AI", "Oracle AI",
    ],
    "policy": [
        "Trump tariffs", "China tariffs", "Iran oil", "copper tariffs",
        "rare earths", "defense stocks", "crypto regulation", "banking regulation",
    ],
    "medical": [
        "FDA approval", "clinical trial", "Phase 2", "Phase 3",
        "drug approval", "complete response letter biotech", "biotech earnings",
    ],
    "macro": [
        "oil prices", "Treasury yields", "Federal Reserve", "jobs report",
        "CPI inflation", "inflation data",
    ],
    "earnings": [
        "earnings beat", "guidance raised", "revenue miss",
        "after-hours movers", "premarket movers",
    ],
}


def _parse_date(value: str | None) -> datetime:
    if not value:
        return datetime.now(CST)
    try:
        dt = parsedate_to_datetime(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=CST)
    except (TypeError, ValueError):
        return datetime.now(CST)


class RssNewsCollector:
    def __init__(
        self,
        delay_seconds: float = 0.05,
        retries: int = 1,
        timeout_seconds: float = 8.0,
        max_entries_per_feed: int = 25,
    ) -> None:
        self.delay_seconds = delay_seconds
        self.retries = retries
        self.timeout_seconds = timeout_seconds
        self.max_entries_per_feed = max_entries_per_feed

    def collect_all(self) -> list[Article]:
        articles: list[Article] = []
        total_keywords = sum(len(keywords) for keywords in KEYWORDS_BY_CATEGORY.values())
        LOGGER.info("Collecting RSS news categories=%s keyword_queries=%s", len(KEYWORDS_BY_CATEGORY), total_keywords)
        for category, keywords in KEYWORDS_BY_CATEGORY.items():
            before = len(articles)
            articles.extend(self.collect_category(category, keywords))
            LOGGER.info("Finished RSS category=%s new_articles=%s total_articles=%s", category, len(articles) - before, len(articles))
        return articles

    def collect_category(self, category: str, keywords: Iterable[str]) -> list[Article]:
        keyword_list = list(keywords)
        articles: list[Article] = []
        for index, keyword in enumerate(keyword_list, start=1):
            LOGGER.info("Fetching RSS category=%s query=%s/%s keyword=%r", category, index, len(keyword_list), keyword)
            url = self._google_news_rss_url(keyword)
            found = self._fetch_feed(url, category)
            LOGGER.info("Fetched RSS category=%s keyword=%r articles=%s", category, keyword, len(found))
            articles.extend(found)
            time.sleep(self.delay_seconds)
        return articles

    def _fetch_feed(self, url: str, category: str) -> list[Article]:
        headers = {"User-Agent": "StockSignalScanner/1.0 (+watchlist research app)"}
        for attempt in range(self.retries + 1):
            try:
                response = tracked_get("rss", url, headers=headers, timeout=self.timeout_seconds, follow_redirects=True)
                response.raise_for_status()
                feed = feedparser.parse(response.text)
                if getattr(feed, "bozo", False):
                    LOGGER.debug("RSS parse warning for %s: %s", url, feed.get("bozo_exception"))
                entries = list(feed.entries)[:self.max_entries_per_feed]
                return [self._entry_to_article(entry, category) for entry in entries]
            except (Exception, TimeoutError) as exc:
                LOGGER.warning("RSS fetch failed attempt=%s url=%s error=%s", attempt + 1, url, exc)
                time.sleep(0.5 + attempt)
        return []

    @staticmethod
    def _google_news_rss_url(keyword: str) -> str:
        return "https://news.google.com/rss/search?q=" + quote_plus(keyword) + "&hl=en-US&gl=US&ceid=US:en"

    @staticmethod
    def _entry_to_article(entry: object, category: str) -> Article:
        title = getattr(entry, "title", "").strip()
        url = getattr(entry, "link", "").strip()
        source = "Google News"
        if hasattr(entry, "source") and getattr(entry.source, "title", None):
            source = entry.source.title
        published = getattr(entry, "published", None) or getattr(entry, "updated", None)
        summary = getattr(entry, "summary", "")
        return Article(
            title=title,
            url=url,
            source=source,
            published_at=_parse_date(published),
            summary=summary,
            category=category,
        )
