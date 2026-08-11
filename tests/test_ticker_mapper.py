from stock_signal_scanner.analysis.ticker_mapper import extract_direct_tickers, map_text_to_tickers


def test_extract_direct_tickers_ignores_common_false_tickers():
    text = "NVDA and AMD rose after AI news, while FDA and CPI headlines hit."
    assert extract_direct_tickers(text) == {"NVDA", "AMD"}


def test_company_name_mapping():
    mappings = map_text_to_tickers("Nvidia and Palantir are expanding enterprise AI.", ["AI software"])
    assert "NVDA" in mappings
    assert "PLTR" in mappings
    assert "MSFT" in mappings
