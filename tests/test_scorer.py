from datetime import UTC, datetime

from stock_signal_scanner.analysis.scorer import score_stock
from stock_signal_scanner.collectors.base import QUALITY_NORMAL, FieldValue
from stock_signal_scanner.collectors.field_merger import MergedSnapshot
from stock_signal_scanner.collectors.rss_news import Article


def _merged(
    ticker: str = "NVDA",
    company_name: str = "Nvidia",
    price: float | None = 100,
    previous_close: float | None = 96,
    daily_change_pct: float | None = 4.2,
    volume: int | None = 2_000_000,
    avg_volume_20d: int | None = 1_000_000,
    market_cap: int | None = 1_000_000_000,
) -> MergedSnapshot:
    now = datetime.now(UTC)
    return MergedSnapshot(
        ticker=ticker,
        company_name=FieldValue(value=company_name, provider="test", observed_at=now, quality=QUALITY_NORMAL),
        price=FieldValue(value=price, provider="test", observed_at=now, quality=QUALITY_NORMAL),
        previous_close=FieldValue(value=previous_close, provider="test", observed_at=now, quality=QUALITY_NORMAL),
        daily_change_pct=FieldValue(value=daily_change_pct, provider="test", observed_at=now, quality=QUALITY_NORMAL),
        volume=FieldValue(value=volume, provider="test", observed_at=now, quality=QUALITY_NORMAL),
        avg_volume_20d=FieldValue(value=avg_volume_20d, provider="test", observed_at=now, quality=QUALITY_NORMAL),
        market_cap=FieldValue(value=market_cap, provider="test", observed_at=now, quality=QUALITY_NORMAL),
    )


def test_score_stock_caps_score_and_includes_reason():
    articles = [
        Article("Nvidia earnings beat as AI chips boom", "https://a.test/1", "A", datetime.now(UTC)),
        Article("NVDA data center demand rises", "https://b.test/2", "B", datetime.now(UTC)),
    ]
    market = _merged()
    signal = score_stock("NVDA", articles, ["AI chips", "earnings"], market, 300_000_000, 500_000)
    assert 0 <= signal.score <= 10
    assert signal.relative_volume == 2.0
    assert "relevant headline" in signal.reason


def test_low_quality_market_gets_risk_penalty():
    articles = [Article("Tiny biotech FDA approval", "https://a.test/1", "A", datetime.now(UTC))]
    market = _merged(
        ticker="PENY", company_name="Penny", price=2,
        avg_volume_20d=10_000, market_cap=50_000_000,
    )
    signal = score_stock("PENY", articles, ["biotech/FDA"], market, 300_000_000, 500_000)
    assert signal.components["risk_penalty"] < 0
