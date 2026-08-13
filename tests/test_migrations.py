"""Tests for the schema migration runner."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from stock_signal_scanner.storage.migrations import (
    ALL_MIGRATIONS,
    Migration,
    get_user_version,
    run_migrations,
)


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(db_path)
    yield conn
    conn.close()


def test_fresh_db_applies_all_migrations(conn: sqlite3.Connection) -> None:
    """A fresh database should get every migration applied."""
    run_migrations(conn, ALL_MIGRATIONS)
    assert get_user_version(conn) == len(ALL_MIGRATIONS)

    # Check that expected tables exist
    tables = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert "articles" in tables
    assert "signals" in tables
    assert "watchlists" in tables
    assert "accuracy_reviews" in tables
    assert "market_snapshots" in tables
    assert "market_bars" in tables


def test_migrations_are_idempotent(conn: sqlite3.Connection) -> None:
    """Running migrations a second time should be a no-op."""
    run_migrations(conn, ALL_MIGRATIONS)
    v1 = get_user_version(conn)
    run_migrations(conn, ALL_MIGRATIONS)
    assert get_user_version(conn) == v1


def test_migrations_are_ordered_contiguously() -> None:
    """Migration versions must be 1, 2, 3, ... with no gaps."""
    versions = [m.version for m in sorted(ALL_MIGRATIONS, key=lambda m: m.version)]
    assert versions == list(range(1, len(ALL_MIGRATIONS) + 1))


def test_partial_migration_resumes(conn: sqlite3.Connection) -> None:
    """If we apply only v1, then apply all, v2+ should run."""
    v1_only = [m for m in ALL_MIGRATIONS if m.version <= 1]
    run_migrations(conn, v1_only)
    assert get_user_version(conn) == 1

    run_migrations(conn, ALL_MIGRATIONS)
    assert get_user_version(conn) == len(ALL_MIGRATIONS)


def test_migration_failure_propagates(conn: sqlite3.Connection) -> None:
    """A failing migration must propagate the exception — no silent rollback."""

    def bad_migration(_conn: sqlite3.Connection) -> None:
        raise RuntimeError("Simulated failure")

    migrations = ALL_MIGRATIONS[:2] + [
        Migration(99, "Always fails", bad_migration),
    ]
    with pytest.raises(RuntimeError, match="Simulated failure"):
        run_migrations(conn, migrations)

    # The first two migrations should have succeeded before the failure
    assert get_user_version(conn) == 2


def test_migration_rollback_midway(conn: sqlite3.Connection) -> None:
    """A migration that fails halfway must roll back every statement."""

    def half_migration(db_conn: sqlite3.Connection) -> None:
        """Creates a table, then fails."""
        db_conn.execute("CREATE TABLE halfway_test (id INTEGER PRIMARY KEY)")
        db_conn.execute("INSERT INTO halfway_test (id) VALUES (1)")
        raise RuntimeError("Failure after partial work")

    migrations = ALL_MIGRATIONS[:1] + [
        Migration(50, "Half migration that fails midway", half_migration),
    ]
    with pytest.raises(RuntimeError, match="Failure after partial work"):
        run_migrations(conn, migrations)

    # The table created by the failing migration must not exist
    tables = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert "halfway_test" not in tables
    assert get_user_version(conn) == 1


def test_existing_data_survives_migration(tmp_path: Path) -> None:
    """Data inserted before migrations must survive the migration."""
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(db_path)

    # Simulate an old database: create tables manually with data
    conn.executescript(
        """
        CREATE TABLE articles (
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
        CREATE TABLE signals (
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
            created_at TEXT NOT NULL
        );
        CREATE TABLE watchlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL UNIQUE,
            generated_at TEXT NOT NULL,
            top_n INTEGER NOT NULL,
            signals_json TEXT NOT NULL
        );
        CREATE TABLE accuracy_reviews (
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
    conn.execute(
        "INSERT INTO articles (hash, title, url, normalized_url, source, published_at, summary, category, created_at) "
        "VALUES ('abc', 'Test', 'http://x', 'http://x', 'src', '2026-01-01', '', 'cat', '2026-01-01')"
    )
    conn.commit()

    # Now run migrations
    from stock_signal_scanner.storage.migrations import migrate_database

    migrate_database(conn)

    # Data must survive
    row = conn.execute("SELECT hash, title FROM articles WHERE hash = 'abc'").fetchone()
    assert row is not None
    assert row[1] == "Test"

    conn.close()
