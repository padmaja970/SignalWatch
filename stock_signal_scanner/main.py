from __future__ import annotations

import argparse
import logging
from collections import defaultdict
from datetime import datetime

from stock_signal_scanner.analysis.ai_verifier import LocalAiVerifier
from stock_signal_scanner.analysis.dedupe import dedupe_articles
from stock_signal_scanner.analysis.scorer import StockSignal, rank_signals, score_stock
from stock_signal_scanner.analysis.theme_classifier import classify_themes
from stock_signal_scanner.analysis.ticker_mapper import map_text_to_tickers
from stock_signal_scanner.clock import new_run_id
from stock_signal_scanner.collectors.http_tracker import HttpTracker
from stock_signal_scanner.collectors.market_data import MarketDataCollector
from stock_signal_scanner.collectors.multi_source import collect_all
from stock_signal_scanner.collectors.rss_news import Article
from stock_signal_scanner.config import CST, settings
from stock_signal_scanner.notifiers.accuracy_reporter import generate_accuracy_report
from stock_signal_scanner.notifiers.html_reporter import generate_html_report
from stock_signal_scanner.storage.database import Database

LOGGER = logging.getLogger(__name__)


def setup_logging() -> None:
    from stock_signal_scanner.config import PROJECT_ROOT
    settings.ensure_paths()
    settings.validate()
    today = datetime.now(CST).strftime("%Y-%m-%d")
    dated_log = str(PROJECT_ROOT / "logs" / f"log_{today}.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.FileHandler(dated_log), logging.StreamHandler()],
    )


def run_once() -> list[StockSignal]:
    run_id = new_run_id()
    LOGGER.info("Starting signal scan run_id=%s", run_id)
    db = Database(settings.database_path)

    raw_articles = collect_all(settings)
    LOGGER.info("Deduplicating raw_articles=%s", len(raw_articles))
    articles = dedupe_articles(raw_articles)
    inserted = db.save_articles(articles)
    LOGGER.info("Collected articles raw=%s unique=%s inserted=%s", len(raw_articles), len(articles), inserted)

    LOGGER.info("Mapping articles to tickers")
    grouped = _group_articles_by_ticker(articles)
    LOGGER.info("Mapped ticker_count=%s tickers=%s", len(grouped), ",".join(sorted(grouped)))
    market_collector = MarketDataCollector()
    market = market_collector.fetch_many(set(grouped))
    signals = _build_signals(grouped, market)
    watchlist = rank_signals(signals, settings.top_n)
    watchlist = LocalAiVerifier(settings).enrich_signals(watchlist, grouped)

    # Persist market snapshots with provenance
    for _ticker, snapshot in market.items():
        db.save_market_snapshot(run_id, snapshot)
    for ticker, (provider, bars) in market_collector.collected_bars.items():
        db.save_market_bars(ticker, provider, bars)

    db.save_signals(run_id, watchlist)
    db.save_watchlist(run_id, watchlist)
    html_path = generate_html_report(settings)
    LOGGER.info("HTML report generated path=%s", html_path)

    http_summary = HttpTracker.instance().summary()
    LOGGER.info(http_summary)
    print(http_summary)
    HttpTracker.instance().reset()

    LOGGER.info("Completed signal scan run_id=%s signals=%s", run_id, len(watchlist))
    _print_watchlist(watchlist)
    return watchlist


def _print_watchlist(signals: list[StockSignal]) -> None:
    print(f"\n{'='*60}")
    print(f"Top {len(signals)} signals:")
    for idx, s in enumerate(signals, 1):
        price = f"${s.price:,.2f}" if s.price else "n/a"
        change = f"{s.daily_change_pct:+.1f}%" if s.daily_change_pct else "n/a"
        rv = f"{s.relative_volume:.1f}x" if s.relative_volume else "n/a"
        print(f"{idx}. {s.ticker} ({s.company_name}) score={s.score} price={price} change={change} vol={rv}")
        print(f"   reason: {s.reason}")
        print(f"   AI: {s.ai_confidence} | {s.ai_summary[:100]}...")
    print(f"{'='*60}")


def _group_articles_by_ticker(articles: list[Article]) -> dict[str, dict]:
    grouped: dict[str, dict] = defaultdict(lambda: {"articles": [], "themes": set(), "mapping_reasons": set()})
    for article in articles:
        themes = classify_themes(article.text)
        mappings = map_text_to_tickers(article.text, themes)
        for ticker, reasons in mappings.items():
            grouped[ticker]["articles"].append(article)
            grouped[ticker]["themes"].update(themes)
            grouped[ticker]["mapping_reasons"].update(reasons)
    return dict(grouped)


def _build_signals(grouped: dict[str, dict], market: dict) -> list[StockSignal]:
    signals: list[StockSignal] = []
    for ticker, data in grouped.items():
        if not data["articles"]:
            continue
        signal = score_stock(
            ticker=ticker,
            articles=data["articles"],
            themes=list(data["themes"]),
            market=market.get(ticker),
            min_market_cap=settings.min_market_cap,
            min_avg_volume=settings.min_avg_volume,
            allow_penny_stocks=settings.allow_penny_stocks,
        )
        signals.append(signal)
    return signals


def run_accuracy_review() -> None:
    """Post-market accuracy review."""
    from stock_signal_scanner.analysis.accuracy_reviewer import run_accuracy_review as _review
    db = Database(settings.database_path)
    date_str = datetime.now(CST).strftime("%Y-%m-%d")
    _review(db, date_str)
    html_path = generate_accuracy_report(settings, date_str)
    LOGGER.info("Accuracy report generated path=%s", html_path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stock Signal Scanner - watchlist only, no trades.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run-once", help="Run one scan now")
    sub.add_parser("scheduler", help="Run scans at 7/9/11/13/15 CST + accuracy review at 16 CST")
    sub.add_parser("accuracy-review", help="Run post-market accuracy review now")
    return parser.parse_args()


def main() -> None:
    setup_logging()
    args = parse_args()
    if args.command == "run-once":
        run_once()
    elif args.command == "scheduler":
        from stock_signal_scanner.scheduler import start_scheduler

        start_scheduler(run_once, run_accuracy_review)
    elif args.command == "accuracy-review":
        run_accuracy_review()



if __name__ == "__main__":
    main()
