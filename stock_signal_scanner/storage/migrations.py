"""Ordered, repeatable schema-migration runner for SQLite.

Each migration is a ``Migration`` namedtuple with an integer ``version``
and a callable ``up``.  The runner records the highest applied version
in ``PRAGMA user_version`` and skips already-applied migrations.

Migrations must be:

- **Ordered** — version numbers must be contiguous starting from 1.
- **Idempotent when practical** — re-running should not error.
- **Transactional** — all migrations run inside a single transaction.
- **Covered by upgrade tests** — see ``tests/test_migrations.py``.

Usage::

    from stock_signal_scanner.storage.migrations import run_migrations

    run_migrations(db_path)
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Migration:
    version: int
    description: str
    up: Callable[[sqlite3.Connection], None]


def run_migrations(conn: sqlite3.Connection, migrations: list[Migration]) -> int:
    """Apply pending migrations.

    Returns the new ``user_version`` after all migrations complete.
    If a migration fails, the exception propagates — no silent rollback.
    """
    # Switch to autocommit mode so we can use explicit BEGIN/COMMIT/ROLLBACK.
    # In the default mode, DDL (CREATE TABLE) auto-commits and cannot be rolled back.
    old_isolation = conn.isolation_level
    conn.isolation_level = None
    try:
        current = _get_version(conn)
        target = max((m.version for m in migrations), default=0)

        if current < target:
            LOGGER.info("Running migrations current=%s target=%s", current, target)

        for migration in sorted(migrations, key=lambda m: m.version):
            if migration.version <= current:
                continue
            LOGGER.info("Applying migration v%s: %s", migration.version, migration.description)
            conn.execute("BEGIN")
            try:
                migration.up(conn)
                _set_version(conn, migration.version)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return _get_version(conn)
    finally:
        conn.isolation_level = old_isolation

def get_user_version(conn: sqlite3.Connection) -> int:
    """Exposing for tests."""
    return _get_version(conn)


def _get_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row else 0


def _set_version(conn: sqlite3.Connection, version: int) -> None:
    conn.execute(f"PRAGMA user_version = {int(version)}")


def _exec(conn: sqlite3.Connection, sql: str) -> None:
    """Execute multiple statements split on semicolons.

    Unlike ``executescript()``, this does NOT auto-commit,
    so it works correctly inside an explicit transaction.
    """
    for stmt in sql.split(";"):
        stripped = stmt.strip()
        if stripped:
            conn.execute(stripped)


# ---------------------------------------------------------------------------
# Migration definitions
# ---------------------------------------------------------------------------

def migration_001_initial(conn: sqlite3.Connection) -> None:
    """Create the original tables that the scanner was born with.

    This migration establishes the baseline schema.  It mirrors the
    original ``SCHEMA`` constant from ``database.py`` so that an existing
    database already at ``user_version=0`` gets the same tables it would
    have had under the old code.
    """
    _exec(conn,
        """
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
    )


def migration_002_indexes(conn: sqlite3.Connection) -> None:
    """Add performance indexes on the original tables."""
    _exec(conn,
        """
        CREATE INDEX IF NOT EXISTS idx_articles_published_at
            ON articles(published_at);

        CREATE INDEX IF NOT EXISTS idx_signals_run_id
            ON signals(run_id);

        CREATE INDEX IF NOT EXISTS idx_signals_created_at
            ON signals(created_at);

        CREATE INDEX IF NOT EXISTS idx_accuracy_reviews_date
            ON accuracy_reviews(date_str);
        """
    )


def migration_003_market_snapshots(conn: sqlite3.Connection) -> None:
    """Field-level market snapshots with provider provenance (Milestone B)."""
    _exec(conn,
        """
        CREATE TABLE IF NOT EXISTS market_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            ticker TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            session TEXT NOT NULL,
            price REAL,
            previous_close REAL,
            daily_change_pct REAL,
            volume INTEGER,
            avg_volume_20d INTEGER,
            relative_volume REAL,
            market_cap INTEGER,
            field_sources_json TEXT NOT NULL DEFAULT '{}',
            quality_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_market_snapshots_run_ticker
            ON market_snapshots(run_id, ticker);

        CREATE INDEX IF NOT EXISTS idx_market_snapshots_ticker_observed
            ON market_snapshots(ticker, observed_at);
        """
    )


def migration_004_market_bars(conn: sqlite3.Connection) -> None:
    """Daily bars for average-volume calculation (Milestone B)."""
    _exec(conn,
        """
        CREATE TABLE IF NOT EXISTS market_bars (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            provider TEXT NOT NULL,
            bar_date TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume INTEGER,
            adjusted_close REAL,
            created_at TEXT NOT NULL,
            UNIQUE(ticker, provider, bar_date)
        );

        CREATE INDEX IF NOT EXISTS idx_market_bars_ticker_date
            ON market_bars(ticker, bar_date);
        """
    )


def migration_005_snapshot_metadata(conn: sqlite3.Connection) -> None:
    """Add per-field observation metadata and idempotent snapshot identity."""
    _exec(conn,
        """
        ALTER TABLE market_snapshots
            ADD COLUMN field_observed_at_json TEXT NOT NULL DEFAULT '{}';

        CREATE UNIQUE INDEX IF NOT EXISTS uq_market_snapshots_run_ticker
            ON market_snapshots(run_id, ticker);
        """
    )


ALL_MIGRATIONS: list[Migration] = [
    Migration(1, "Initial tables (articles, signals, watchlists, accuracy_reviews)", migration_001_initial),
    Migration(2, "Performance indexes", migration_002_indexes),
    Migration(3, "market_snapshots table (Milestone B)", migration_003_market_snapshots),
    Migration(4, "market_bars table (Milestone B)", migration_004_market_bars),
    Migration(5, "market snapshot observation metadata and identity", migration_005_snapshot_metadata),
]


def migrate_database(conn: sqlite3.Connection) -> int:
    """Apply all pending migrations to the given connection."""
    return run_migrations(conn, ALL_MIGRATIONS)
