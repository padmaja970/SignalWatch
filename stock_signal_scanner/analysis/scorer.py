from __future__ import annotations

from dataclasses import dataclass, field

from stock_signal_scanner.collectors.field_merger import MergedSnapshot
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


T = float | int | str | None


def _fv(market: MergedSnapshot | None, field_name: str) -> T:
    """Helper: get .value from a FieldValue on MergedSnapshot, or None."""
    if market is None:
        return None
    fv = getattr(market, field_name, None)
    return fv.value if fv is not None else None


def score_stock(
    ticker: str,
    articles: list[Article],
    themes: list[str],
    market: MergedSnapshot | None,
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

    company_name = _fv(market, "company_name")
    price = _fv(market, "price")
    daily_change = _fv(market, "daily_change_pct")
    market_cap = _fv(market, "market_cap")
    avg_volume = _fv(market, "avg_volume_20d")

    return StockSignal(
        ticker=ticker,
        company_name=str(company_name) if company_name else ticker,
        score=score,
        price=float(price) if price is not None else None,
        daily_change_pct=float(daily_change) if daily_change is not None else None,
        relative_volume=market.relative_volume if market else None,
        themes=sorted(set(themes)),
        reason=_build_reason(articles, themes, market, components),
        source_links=source_links,
        market_cap=int(market_cap) if market_cap is not None else None,
        avg_volume=int(avg_volume) if avg_volume is not None else None,
        components=components,
    )


def _momentum_score(market: MergedSnapshot | None) -> float:
    change = _fv(market, "daily_change_pct")
    if change is None:
        return 0.0
    change = float(change)
    if change >= 6:
        return 1.7
    if change >= 3:
        return 2.0
    if change >= 1:
        return 1.2
    if change >= -1:
        return 0.5
    return 0.0


def _volume_score(market: MergedSnapshot | None) -> float:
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
    market: MergedSnapshot | None,
    min_market_cap: int,
    min_avg_volume: int,
    allow_penny_stocks: bool,
) -> float:
    penalty = 0.0
    if market is None:
        return -1.0

    market_cap = _fv(market, "market_cap")
    if market_cap is not None and int(market_cap) < min_market_cap:
        penalty -= 0.8

    avg_vol = _fv(market, "avg_volume_20d")
    if avg_vol is not None and int(avg_vol) < min_avg_volume:
        penalty -= 0.7

    price = _fv(market, "price")
    if not allow_penny_stocks and price is not None and float(price) < 5:
        penalty -= 0.8

    change = _fv(market, "daily_change_pct")
    if change is not None and abs(float(change)) > 18:
        penalty -= 0.7

    return max(-2.0, penalty)


def _build_reason(
    articles: list[Article],
    themes: list[str],
    market: MergedSnapshot | None,
    components: dict[str, float],
) -> str:
    bits = [f"{len(articles)} relevant headline(s)"]
    if themes:
        bits.append("themes: " + ", ".join(sorted(set(themes))[:3]))
    if market and market.relative_volume:
        bits.append(f"relative volume {market.relative_volume:.1f}x")
    change = _fv(market, "daily_change_pct")
    if change is not None:
        bits.append(f"daily move {float(change):+.1f}%")
    if components.get("risk_penalty", 0) < 0:
        bits.append("risk filters reduced score")
    return "; ".join(bits) + "."


def rank_signals(signals: list[StockSignal], top_n: int) -> list[StockSignal]:
    return sorted(signals, key=lambda signal: signal.score, reverse=True)[:top_n]
