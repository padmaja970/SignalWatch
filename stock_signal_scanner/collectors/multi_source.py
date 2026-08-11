"""Multi-source news collection orchestrator.

Reads the NEWS_SOURCES env var to determine which collectors to run
and in what order. Each source returns the same ``Article`` list, so
they all feed into the same dedupe + scoring pipeline.

Priority is set by order in NEWS_SOURCES, e.g.:

    NEWS_SOURCES=newsapi,finnhub,alpha_vantage,rss
"""

from __future__ import annotations

import logging

from stock_signal_scanner.collectors.alpha_vantage_collector import AlphaVantageCollector
from stock_signal_scanner.collectors.finnhub_collector import FinnhubCollector
from stock_signal_scanner.collectors.newsapi_collector import NewsApiCollector
from stock_signal_scanner.collectors.rss_news import Article, RssNewsCollector
from stock_signal_scanner.analysis.ticker_mapper import KNOWN_TICKERS
from stock_signal_scanner.config import Settings

LOGGER = logging.getLogger(__name__)


def collect_all(settings: Settings) -> list[Article]:
    """Collect articles from all configured sources in priority order."""
    sources = [s.strip() for s in settings.news_sources.split(",") if s.strip()]
    LOGGER.info("Collecting news from sources=%s order=%s", len(sources), " -> ".join(sources))

    all_articles: list[Article] = []
    known_tickers = sorted(KNOWN_TICKERS)

    for source in sources:
        if source == "newsapi":
            articles = _collect_newsapi(settings)
        elif source == "finnhub":
            articles = _collect_finnhub(settings, known_tickers)
        elif source == "alpha_vantage":
            articles = _collect_alpha_vantage(settings)
        elif source == "rss":
            articles = RssNewsCollector().collect_all()
        else:
            LOGGER.warning("Unknown news source=%r, skipping", source)
            continue
        LOGGER.info(
            "Source=%s collected=%s cumulative=%s",
            source, len(articles), len(all_articles) + len(articles),
        )
        all_articles.extend(articles)

    return all_articles


def _collect_newsapi(settings: Settings) -> list[Article]:
    collector = NewsApiCollector(
        api_key=settings.newsapi_key,
        domains=settings.newsapi_domains,
        page_size=settings.newsapi_page_size,
    )
    return collector.collect()


def _collect_finnhub(settings: Settings, known_tickers: list[str]) -> list[Article]:
    collector = FinnhubCollector(
        api_key=settings.finnhub_api_key,
        fetch_ticker_news=settings.finnhub_ticker_news,
    )
    return collector.collect(known_tickers=known_tickers)


def _collect_alpha_vantage(settings: Settings) -> list[Article]:
    collector = AlphaVantageCollector(
        api_key=settings.alpha_vantage_key,
        limit=settings.alpha_vantage_news_limit,
    )
    return collector.collect()
