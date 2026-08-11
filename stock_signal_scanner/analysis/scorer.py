from __future__ import annotations

from dataclasses import dataclass, field

from stock_signal_scanner.collectors.market_data import MarketSnapshot
from stock_signal_scanner.collectors.rss_news import Article

CATALYST_THEMES = {"earnings", "biotech/FDA"}
POLICY_THEMES = {"copper/tariffs/critical minerals", "oil/Iran/Hormuz", "defense/geopolitics", "crypto/regulation", "banking regulation"}


@dataclass(frozen=True)
class StockSignal:
    ticker: str
    company_name: str
    score: float
    price: float | None
    daily_change_pct: float | None
    relative_volume: float | None
    themes: list[str]
    reason: str
    source_links: list[str]
    market_cap: int | None = None
    avg_volume: int | None = None
    components: dict[str, float] = field(default_factory=dict)
    ai_confidence: str = "Not enabled"
    ai_summary: str = ""


def score_stock(
    ticker: str,
    articles: list[Article],
    themes: list[str],
    market: MarketSnapshot | None,
    min_market_cap: int,
    min_avg_volume: int,
    allow_penny_stocks: bool = False,
) -> StockSignal:
    unique_sources = {article.source for article in articles if article.source}
    source_links = list(dict.fromkeys(article.url for article in articles if article.url))[:5]

    news_relevance = min(3.0, 0.8 + len(articles) * 0.45 + len(themes) * 0.25)
    source_score = min(1.5, len(unique_sources) * 0.5)
    momentum = _momentum_score(market)
    volume = _volume_score(market)
    catalyst = 1.0 if CATALYST_THEMES.intersection(themes) else 0.0
    policy = 1.0 if POLICY_THEMES.intersection(themes) else 0.0
    risk = _risk_penalty(market, min_market_cap, min_avg_volume, allow_penny_stocks)

    components = {
        "news_relevance": news_relevance,
        "independent_sources": source_score,
        "market_momentum": momentum,
        "unusual_volume": volume,
        "earnings_or_fda_catalyst": catalyst,
        "policy_sensitivity": policy,
        "risk_penalty": risk,
    }
    raw_score = sum(components.values())
    score = round(max(0.0, min(10.0, raw_score)), 1)
    return StockSignal(
        ticker=ticker,
        company_name=(market.company_name if market else ticker) or ticker,
        score=score,
        price=market.price if market else None,
        daily_change_pct=market.daily_change_pct if market else None,
        relative_volume=market.relative_volume if market else None,
        themes=sorted(set(themes)),
        reason=_build_reason(articles, themes, market, components),
        source_links=source_links,
        market_cap=market.market_cap if market else None,
        avg_volume=market.avg_volume if market else None,
        components=components,
    )


def _momentum_score(market: MarketSnapshot | None) -> float:
    if market is None or market.daily_change_pct is None:
        return 0.0
    change = market.daily_change_pct
    if change >= 6:
        return 1.7
    if change >= 3:
        return 2.0
    if change >= 1:
        return 1.2
    if change >= -1:
        return 0.5
    return 0.0


def _volume_score(market: MarketSnapshot | None) -> float:
    rel_volume = market.relative_volume if market else None
    if rel_volume is None:
        return 0.0
    if rel_volume >= 2.0:
        return 1.0
    if rel_volume >= 1.5:
        return 0.7
    if rel_volume >= 1.1:
        return 0.4
    return 0.0


def _risk_penalty(
    market: MarketSnapshot | None,
    min_market_cap: int,
    min_avg_volume: int,
    allow_penny_stocks: bool,
) -> float:
    penalty = 0.0
    if market is None:
        return -1.0
    if market.market_cap is not None and market.market_cap < min_market_cap:
        penalty -= 0.8
    if market.avg_volume is not None and market.avg_volume < min_avg_volume:
        penalty -= 0.7
    if not allow_penny_stocks and market.price is not None and market.price < 5:
        penalty -= 0.8
    if market.daily_change_pct is not None and abs(market.daily_change_pct) > 18:
        penalty -= 0.7
    return max(-2.0, penalty)


def _build_reason(
    articles: list[Article],
    themes: list[str],
    market: MarketSnapshot | None,
    components: dict[str, float],
) -> str:
    bits = [f"{len(articles)} relevant headline(s)"]
    if themes:
        bits.append("themes: " + ", ".join(sorted(set(themes))[:3]))
    if market and market.relative_volume:
        bits.append(f"relative volume {market.relative_volume:.1f}x")
    if market and market.daily_change_pct is not None:
        bits.append(f"daily move {market.daily_change_pct:+.1f}%")
    if components.get("risk_penalty", 0) < 0:
        bits.append("risk filters reduced score")
    return "; ".join(bits) + "."


def rank_signals(signals: list[StockSignal], top_n: int) -> list[StockSignal]:
    return sorted(signals, key=lambda signal: signal.score, reverse=True)[:top_n]
