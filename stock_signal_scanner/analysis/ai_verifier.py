from __future__ import annotations

import logging
import re
from dataclasses import replace

from stock_signal_scanner.analysis.scorer import StockSignal
from stock_signal_scanner.collectors.http_tracker import tracked_post
from stock_signal_scanner.collectors.rss_news import Article
from stock_signal_scanner.config import Settings

LOGGER = logging.getLogger(__name__)


class LocalAiVerifier:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def enabled(self) -> bool:
        return self.settings.ai_enabled

    def enrich_signals(self, signals: list[StockSignal], grouped_articles: dict[str, dict]) -> list[StockSignal]:
        if not self.enabled():
            return signals

        enriched: list[StockSignal] = []
        for index, signal in enumerate(signals, start=1):
            if index > self.settings.ai_max_signals:
                enriched.append(signal)
                continue
            try:
                articles = grouped_articles.get(signal.ticker, {}).get("articles", [])
                LOGGER.info("AI verifying ticker=%s progress=%s/%s", signal.ticker, index, min(len(signals), self.settings.ai_max_signals))
                ai_text = self.verify_signal(signal, articles)
                enriched.append(_apply_ai_result(signal, ai_text))
            except Exception as exc:
                LOGGER.warning("AI verification failed ticker=%s error=%s", signal.ticker, exc)
                enriched.append(replace(signal, ai_confidence="Unavailable", ai_summary=f"Local AI verification failed: {exc}"))
        return enriched

    def verify_signal(self, signal: StockSignal, articles: list[Article]) -> str:
        payload = {
            "model": self.settings.ai_model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a cautious stock-news verification assistant. "
                        "Do not give buy or sell advice. Verify whether the signal is supported by the supplied headlines only. "
                        "Be skeptical of weak source diversity, vague headlines, stale/repeated news, and ticker mismatch."
                    ),
                },
                {"role": "user", "content": _build_prompt(signal, articles)},
            ],
            "stream": False,
        }
        response = tracked_post(
            "ai_ollama",
            self.settings.ai_base_url,
            json=payload,
            timeout=self.settings.ai_timeout_seconds,
        )
        response.raise_for_status()
        data = response.json()
        return str(data.get("message", {}).get("content", "").strip())


def _build_prompt(signal: StockSignal, articles: list[Article]) -> str:
    headlines = "\n".join(
        f"- {article.title} | source={article.source} | url={article.url}"
        for article in articles[:8]
    )
    return f"""
Evaluate this stock watchlist signal using only the supplied data.

Ticker: {signal.ticker}
Company: {signal.company_name}
Rules score: {signal.score}
Price: {signal.price}
Daily change pct: {signal.daily_change_pct}
Relative volume: {signal.relative_volume}
Themes: {', '.join(signal.themes) or 'none'}
Rule-based reason: {signal.reason}

Headlines:
{headlines or '- No headlines supplied'}

Return exactly this format:
Confidence: High|Medium|Low
Summary: One short sentence explaining whether the headlines support the signal.
Checks: One short sentence about source quality, ticker relevance, or uncertainty.
""".strip()


def _apply_ai_result(signal: StockSignal, ai_text: str) -> StockSignal:
    confidence = _extract_confidence(ai_text)
    summary = _compact(ai_text)
    return replace(signal, ai_confidence=confidence, ai_summary=summary)


def _extract_confidence(text: str) -> str:
    """Extract confidence level from AI text.

    Handles markdown-bold variants like ``**Confidence:** High``
    as well as plain ``Confidence: High``.
    """
    # Strip markdown bold/italic markers and normalise whitespace
    cleaned = re.sub(r"[*_#`]+", "", text).lower()
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    match = re.search(r"confidence\s*:\s*(high|medium|low)", cleaned)
    if match:
        return match.group(1).capitalize()
    return "Unknown"


def _compact(text: str, max_chars: int = 700) -> str:
    compacted = " ".join(text.split())
    if len(compacted) <= max_chars:
        return compacted
    return compacted[: max_chars - 3].rstrip() + "..."
