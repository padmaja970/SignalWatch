from datetime import datetime, timezone

from stock_signal_scanner.analysis.scorer import score_stock
from stock_signal_scanner.collectors.market_data import MarketSnapshot
from stock_signal_scanner.collectors.rss_news import Article


def test_score_stock_caps_score_and_includes_reason():
    articles = [
        Article("Nvidia earnings beat as AI chips boom", "https://a.test/1", "A", datetime.now(timezone.utc)),
        Article("NVDA data center demand rises", "https://b.test/2", "B", datetime.now(timezone.utc)),
    ]
    market = MarketSnapshot(
        ticker="NVDA",
        company_name="Nvidia",
        price=100,
        previous_close=96,
        daily_change_pct=4.2,
        volume=2_000_000,
        avg_volume=1_000_000,
        market_cap=1_000_000_000,
    )
    signal = score_stock("NVDA", articles, ["AI chips", "earnings"], market, 300_000_000, 500_000)
    assert 0 <= signal.score <= 10
    assert signal.relative_volume == 2.0
    assert "relevant headline" in signal.reason


def test_low_quality_market_gets_risk_penalty():
    articles = [Article("Tiny biotech FDA approval", "https://a.test/1", "A", datetime.now(timezone.utc))]
    market = MarketSnapshot("PENY", price=2, avg_volume=10_000, market_cap=50_000_000)
    signal = score_stock("PENY", articles, ["biotech/FDA"], market, 300_000_000, 500_000)
    assert signal.components["risk_penalty"] < 0
