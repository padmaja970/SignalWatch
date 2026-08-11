from __future__ import annotations

import hashlib
from datetime import datetime
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from stock_signal_scanner.collectors.rss_news import Article

TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ocid"}


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in TRACKING_PARAMS])
    return urlunparse((parsed.scheme, parsed.netloc.lower(), parsed.path.rstrip("/"), "", query, ""))


def article_hash(article: Article) -> str:
    raw = f"{normalize_url(article.url)}|{article.title.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def dedupe_articles(articles: list[Article], title_threshold: int = 92) -> list[Article]:
    unique: list[Article] = []
    seen_urls: set[str] = set()
    for article in sorted(articles, key=lambda item: item.published_at, reverse=True):
        normalized = normalize_url(article.url)
        if not article.title or not normalized or normalized in seen_urls:
            continue
        if _has_similar_title(article, unique, title_threshold):
            continue
        seen_urls.add(normalized)
        unique.append(article)
    return unique


def is_same_day(left: datetime, right: datetime) -> bool:
    return left.date() == right.date()


def _has_similar_title(article: Article, existing: list[Article], threshold: int) -> bool:
    for other in existing:
        if is_same_day(article.published_at, other.published_at):
            if _title_similarity(article.title, other.title) >= threshold:
                return True
    return False


def _title_similarity(left: str, right: str) -> int:
    left_words = set(left.lower().split())
    right_words = set(right.lower().split())
    if not left_words or not right_words:
        return 0

    left_tokens = " ".join(sorted(left_words))
    right_tokens = " ".join(sorted(right_words))
    sequence_score = SequenceMatcher(None, left_tokens, right_tokens).ratio() * 100
    overlap_score = (len(left_words & right_words) / min(len(left_words), len(right_words))) * 100
    return round(max(sequence_score, overlap_score))
