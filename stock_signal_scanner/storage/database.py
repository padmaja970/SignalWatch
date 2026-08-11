from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from stock_signal_scanner.analysis.dedupe import article_hash, normalize_url
from stock_signal_scanner.analysis.scorer import StockSignal
from stock_signal_scanner.collectors.rss_news import Article
from stock_signal_scanner.config import CST

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hash TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    normalized_url TEXT NOT NULL UNIQUE,
    source TEXT,
    published_at TEXT,
    summary TEXT,
    category TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    ticker TEXT NOT NULL,
    company_name TEXT,
    score REAL NOT NULL,
    price REAL,
    daily_change_pct REAL,
    relative_volume REAL,
    market_cap INTEGER,
    avg_volume INTEGER,
    themes_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    source_links_json TEXT NOT NULL,
    components_json TEXT NOT NULL,
    ai_confidence TEXT DEFAULT 'Not enabled',
    ai_summary TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL UNIQUE,
    generated_at TEXT NOT NULL,
    top_n INTEGER NOT NULL,
    signals_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accuracy_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date_str TEXT NOT NULL,
    run_id TEXT NOT NULL,
    ticker TEXT NOT NULL,
    signal_time TEXT NOT NULL,
    ai_confidence TEXT,
    predicted_direction TEXT NOT NULL,
    signal_change_pct REAL,
    actual_close_price REAL,
    actual_change_pct REAL,
    is_accurate INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

"""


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
            conn.executescript(SCHEMA)
            _ensure_column(conn, "signals", "ai_confidence", "TEXT DEFAULT 'Not enabled'")
            _ensure_column(conn, "signals", "ai_summary", "TEXT DEFAULT ''")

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


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _now() -> str:
    return datetime.now(CST).isoformat()
