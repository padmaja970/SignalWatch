from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from stock_signal_scanner.analysis.dedupe import article_hash, normalize_url
from stock_signal_scanner.analysis.scorer import StockSignal
from stock_signal_scanner.clock import utc_now
from stock_signal_scanner.collectors.rss_news import Article
from stock_signal_scanner.storage.migrations import migrate_database


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.init()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init(self) -> None:
        with self.connect() as conn:
            migrate_database(conn)

    def save_articles(self, articles: list[Article]) -> int:
        created_at = _now()
        inserted = 0
        with self.connect() as conn:
            for article in articles:
                result = conn.execute(
                    """
                    INSERT OR IGNORE INTO articles
                    (hash, title, url, normalized_url, source, published_at, summary, category, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        article_hash(article), article.title, article.url, normalize_url(article.url),
                        article.source, article.published_at.isoformat(), article.summary,
                        article.category, created_at,
                    ),
                )
                inserted += result.rowcount
        return inserted

    def save_signals(self, run_id: str, signals: list[StockSignal]) -> None:
        created_at = _now()
        with self.connect() as conn:
            for signal in signals:
                conn.execute(
                    """
                    INSERT INTO signals
                    (run_id, ticker, company_name, score, price, daily_change_pct, relative_volume,
                     market_cap, avg_volume, themes_json, reason, source_links_json, components_json,
                     ai_confidence, ai_summary, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id, signal.ticker, signal.company_name, signal.score, signal.price,
                        signal.daily_change_pct, signal.relative_volume, signal.market_cap, signal.avg_volume,
                        json.dumps(signal.themes), signal.reason, json.dumps(signal.source_links),
                        json.dumps(signal.components), signal.ai_confidence, signal.ai_summary, created_at,
                    ),
                )

    def save_accuracy_reviews(self, date_str: str, reviews: list[dict]) -> int:
        """Save accuracy reviews. Returns count inserted."""
        created_at = _now()
        with self.connect() as conn:
            for review in reviews:
                conn.execute(
                    """
                    INSERT INTO accuracy_reviews
                    (date_str, run_id, ticker, signal_time, ai_confidence, predicted_direction,
                     signal_change_pct, actual_close_price, actual_change_pct, is_accurate, reason, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        date_str, review["run_id"], review["ticker"], review["signal_time"],
                        review["ai_confidence"], review["predicted_direction"],
                        review["signal_change_pct"], review["actual_close_price"],
                        review["actual_change_pct"], 1 if review["is_accurate"] else 0,
                        review["reason"], created_at,
                    ),
                )
        return len(reviews)

    def get_accuracy_reviews(self, date_str: str) -> list[dict]:
        """Fetch accuracy reviews for a given date."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT run_id, ticker, signal_time, ai_confidence, predicted_direction,
                       signal_change_pct, actual_close_price, actual_change_pct, is_accurate, reason
                FROM accuracy_reviews WHERE date_str = ? ORDER BY signal_time DESC, ticker
                """,
                (date_str,),
            ).fetchall()
            return [dict(row) for row in rows]

    def save_watchlist(self, run_id: str, signals: list[StockSignal]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO watchlists (run_id, generated_at, top_n, signals_json)
                VALUES (?, ?, ?, ?)
                """,
                (run_id, _now(), len(signals), json.dumps([_signal_to_dict(signal) for signal in signals])),
            )

    def save_market_snapshot(self, run_id: str, snapshot) -> None:
        """Persist a merged market snapshot with provenance."""
        data = snapshot.to_dict() if hasattr(snapshot, "to_dict") else snapshot
        ticker = data.get("ticker", "")
        field_sources = data.get("field_sources", {})
        quality = data.get("quality", {})
        field_observed_at = data.get("field_observed_at", {})
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO market_snapshots
                    (run_id, ticker, observed_at, session, price, previous_close,
                     daily_change_pct, volume, avg_volume_20d, relative_volume,
                     market_cap, field_sources_json, quality_json,
                     field_observed_at_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id, ticker) DO UPDATE SET
                    observed_at=excluded.observed_at,
                    session=excluded.session,
                    price=excluded.price,
                    previous_close=excluded.previous_close,
                    daily_change_pct=excluded.daily_change_pct,
                    volume=excluded.volume,
                    avg_volume_20d=excluded.avg_volume_20d,
                    relative_volume=excluded.relative_volume,
                    market_cap=excluded.market_cap,
                    field_sources_json=excluded.field_sources_json,
                    quality_json=excluded.quality_json,
                    field_observed_at_json=excluded.field_observed_at_json,
                    created_at=excluded.created_at
                """,
                (
                    run_id, ticker, data.get("observed_at") or _now(), data.get("session", "unknown"),
                    data.get("price"), data.get("previous_close"),
                    data.get("daily_change_pct"), data.get("volume"),
                    data.get("avg_volume_20d"), data.get("relative_volume"),
                    data.get("market_cap"),
                    json.dumps(field_sources), json.dumps(quality),
                    json.dumps(field_observed_at),
                    _now(),
                ),
            )

    def save_market_bars(self, ticker: str, provider: str, bars: list) -> None:
        """Persist daily bars for average-volume reproducibility."""
        created_at = _now()
        with self.connect() as conn:
            for bar in bars:
                conn.execute(
                    """
                    INSERT INTO market_bars
                        (ticker, provider, bar_date, open, high, low, close,
                         volume, adjusted_close, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(ticker, provider, bar_date) DO UPDATE SET
                        open=excluded.open,
                        high=excluded.high,
                        low=excluded.low,
                        close=excluded.close,
                        volume=excluded.volume,
                        adjusted_close=excluded.adjusted_close,
                        created_at=excluded.created_at
                    """,
                    (
                        ticker, provider, bar.bar_date.isoformat(),
                        bar.open, bar.high, bar.low, bar.close,
                        bar.volume, bar.adjusted_close, created_at,
                    ),
                )

def _signal_to_dict(signal: StockSignal) -> dict:
    return {
        "ticker": signal.ticker,
        "company_name": signal.company_name,
        "score": signal.score,
        "price": signal.price,
        "daily_change_pct": signal.daily_change_pct,
        "relative_volume": signal.relative_volume,
        "themes": signal.themes,
        "reason": signal.reason,
        "source_links": signal.source_links,
        "components": signal.components,
        "ai_confidence": signal.ai_confidence,
        "ai_summary": signal.ai_summary,
    }


def _now() -> str:
    return utc_now().isoformat()
