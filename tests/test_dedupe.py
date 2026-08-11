from datetime import datetime, timezone

from stock_signal_scanner.analysis.dedupe import dedupe_articles, normalize_url
from stock_signal_scanner.collectors.rss_news import Article


def test_normalize_url_removes_tracking():
    assert normalize_url("https://Example.com/path/?utm_source=x&a=1") == "https://example.com/path?a=1"


def test_dedupe_articles_by_url_and_similar_title():
    now = datetime.now(timezone.utc)
    articles = [
        Article("Nvidia rises on AI demand", "https://a.test/story?utm_source=x", "A", now),
        Article("Nvidia rises on AI demand", "https://a.test/story", "B", now),
        Article("Nvidia jumps on strong AI demand", "https://b.test/other", "C", now),
    ]
    unique = dedupe_articles(articles, title_threshold=80)
    assert len(unique) == 1
