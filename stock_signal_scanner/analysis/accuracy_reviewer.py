"""Post-market accuracy review.

Fetches closing prices for all signals generated today, compares predicted
vs actual direction, and optionally asks local AI for a reason.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime

from stock_signal_scanner.collectors.http_tracker import tracked_get
from stock_signal_scanner.config import CST, settings
from stock_signal_scanner.storage.database import Database

LOGGER = logging.getLogger(__name__)


def _direction(change_pct: float | None) -> str:
    if change_pct is None:
        return "neutral"
    if change_pct > 0:
        return "up"
    if change_pct < 0:
        return "down"
    return "neutral"


def _fetch_close_price(ticker: str) -> tuple[float | None, float | None]:
    """Fetch closing price and change % from Finnhub."""
    try:
        response = tracked_get(
            "finnhub",
            "https://finnhub.io/api/v1/quote",
            params={"symbol": ticker, "token": settings.finnhub_api_key},
            timeout=10.0,
        )
        response.raise_for_status()
        data = response.json()
        price = float(data.get("c")) if data.get("c") else None
        change_pct = float(data.get("dp")) if data.get("dp") else None
        return price, change_pct
    except Exception as exc:
        LOGGER.warning("Failed to fetch close price ticker=%s error=%s", ticker, exc)
        return None, None


def _ai_reason(ticker: str, predicted: str, actual: str, signal_change: float | None, actual_change: float | None) -> str:
    """Ask local AI for a reason. Falls back to rule-based if AI disabled."""
    if not settings.ai_enabled:
        return f"Predicted {predicted}, actual {actual}. {'Match' if predicted == actual else 'Mismatch'}."

    prompt = f"""Ticker: {ticker}
Predicted direction at signal time: {predicted} (change was {signal_change or 'n/a'}%)
Actual market direction at close: {actual} (change was {actual_change or 'n/a'}%)
Was the prediction accurate? {'Yes' if predicted == actual else 'No'}.
Give a one-sentence reason why."""

    try:
        import requests
        response = requests.post(
            settings.ai_base_url,
            json={
                "model": settings.ai_model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
            },
            timeout=settings.ai_timeout_seconds,
        )
        response.raise_for_status()
        return response.json().get("message", {}).get("content", "").strip()[:200]
    except Exception as exc:
        LOGGER.debug("AI reason failed ticker=%s error=%s", ticker, exc)
        return f"Predicted {predicted}, actual {actual}. {'Match' if predicted == actual else 'Mismatch'}."


def run_accuracy_review(db: Database, date_str: str | None = None) -> list[dict]:
    """Run accuracy review for a given date. Returns review records."""
    if date_str is None:
        date_str = datetime.now(CST).strftime("%Y-%m-%d")

    LOGGER.info("Starting accuracy review date=%s", date_str)

    # Fetch all signals for the day
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT s.run_id, s.ticker, s.ai_confidence, s.daily_change_pct, w.generated_at
            FROM signals s
            JOIN watchlists w ON s.run_id = w.run_id
            WHERE date(s.created_at) = date(?)
            ORDER BY w.generated_at DESC, s.ticker
            """,
            (date_str,),
        ).fetchall()

    if not rows:
        LOGGER.info("No signals found for date=%s", date_str)
        return []

    LOGGER.info("Reviewing signals count=%s", len(rows))

    reviews: list[dict] = []
    for row in rows:
        ticker = row["ticker"]
        signal_change = row["daily_change_pct"]
        predicted = _direction(signal_change)

        actual_price, actual_change = _fetch_close_price(ticker)
        actual = _direction(actual_change)
        is_accurate = predicted == actual

        reason = _ai_reason(ticker, predicted, actual, signal_change, actual_change)

        reviews.append({
            "run_id": row["run_id"],
            "ticker": ticker,
            "signal_time": row["generated_at"],
            "ai_confidence": row["ai_confidence"] or "n/a",
            "predicted_direction": predicted,
            "signal_change_pct": signal_change,
            "actual_close_price": actual_price,
            "actual_change_pct": actual_change,
            "is_accurate": is_accurate,
            "reason": reason,
        })

    db.save_accuracy_reviews(date_str, reviews)
    LOGGER.info("Accuracy review complete date=%s reviewed=%s accurate=%s",
                date_str, len(reviews), sum(1 for r in reviews if r["is_accurate"]))
    return reviews
