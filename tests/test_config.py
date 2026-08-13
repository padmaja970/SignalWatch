"""Tests for config validation and provider wiring."""

from __future__ import annotations

import pytest

from stock_signal_scanner.config import KNOWN_MARKET_PROVIDERS, Settings


def test_provider_list_parsed():
    """MARKET_DATA_PROVIDERS should parse into an ordered list."""
    s = Settings(market_data_providers="finnhub,yfinance")
    assert s.provider_list == ["finnhub", "yfinance"]


def test_validate_rejects_unknown_provider():
    """Unknown provider names should fail validation."""
    s = Settings(market_data_providers="finnhub,bogus_provider")
    with pytest.raises(ValueError, match="Unknown market-data provider 'bogus_provider'"):
        s.validate()


def test_validate_rejects_missing_key():
    """Provider without required key should fail validation."""
    s = Settings(market_data_providers="finnhub", finnhub_api_key="")
    with pytest.raises(ValueError, match="FINNHUB_API_KEY"):
        s.validate()


def test_validate_rejects_nonpositive_values():
    """Non-positive lookback/session values should fail."""
    s = Settings(market_history_lookback_days=0)
    with pytest.raises(ValueError, match="MARKET_HISTORY_LOOKBACK_DAYS"):
        s.validate()


def test_known_market_providers_complete():
    """All expected providers should be in the known set."""
    assert KNOWN_MARKET_PROVIDERS == {"finnhub", "marketstack", "alpha_vantage", "twelve_data", "yfinance"}


def test_validate_accepts_valid_config():
    """Valid config should pass validation without raising."""
    s = Settings(
        market_data_providers="finnhub,yfinance",
        finnhub_api_key="test_key",
        market_history_lookback_days=35,
        average_volume_sessions=20,
        market_data_max_age_seconds=900,
    )
    s.validate()  # should not raise
