from __future__ import annotations

import re
from collections import defaultdict

COMPANY_TO_TICKER: dict[str, str] = {
    "nvidia": "NVDA",
    "advanced micro devices": "AMD",
    "amd": "AMD",
    "palantir": "PLTR",
    "arista": "ANET",
    "broadcom": "AVGO",
    "microsoft": "MSFT",
    "amazon": "AMZN",
    "google": "GOOGL",
    "alphabet": "GOOGL",
    "oracle": "ORCL",
    "micron": "MU",
    "marvell": "MRVL",
    "salesforce": "CRM",
    "snowflake": "SNOW",
    "dell": "DELL",
    "super micro": "SMCI",
    "vertiv": "VRT",
    "eaton": "ETN",
    "caterpillar": "CAT",
    "constellation energy": "CEG",
    "freeport": "FCX",
    "teck": "TECK",
    "southern copper": "SCCO",
    "mp materials": "MP",
    "niocorp": "NB",
    "exxon": "XOM",
    "chevron": "CVX",
    "occidental": "OXY",
    "conocophillips": "COP",
    "halliburton": "HAL",
    "schlumberger": "SLB",
    "lockheed": "LMT",
    "raytheon": "RTX",
    "rtx": "RTX",
    "northrop": "NOC",
    "general dynamics": "GD",
}

THEME_TO_TICKERS: dict[str, list[str]] = {
    "AI chips": ["NVDA", "AMD", "AVGO", "MRVL", "MU"],
    "AI software": ["PLTR", "MSFT", "ORCL", "CRM", "SNOW"],
    "AI infrastructure/data centers": ["ANET", "DELL", "SMCI", "VRT", "ETN", "CAT", "CEG"],
    "copper/tariffs/critical minerals": ["FCX", "TECK", "SCCO", "MP", "NB"],
    "oil/Iran/Hormuz": ["XOM", "CVX", "OXY", "COP", "HAL", "SLB"],
    "defense/geopolitics": ["LMT", "RTX", "NOC", "GD"],
    "AI": ["NVDA", "AMD", "PLTR", "MSFT", "AVGO"],
}

COMMON_FALSE_TICKERS = {
    "AI", "CEO", "CFO", "SEC", "FDA", "CPI", "GDP", "USA", "US", "EU", "IPO", "EPS",
    "ETF", "NYSE", "NASDAQ", "CRL", "COVID", "OPEC", "Fed".upper(),
}

KNOWN_TICKERS = set(COMPANY_TO_TICKER.values()) | {
    ticker for tickers in THEME_TO_TICKERS.values() for ticker in tickers
}

TICKER_RE = re.compile(r"(?<![A-Za-z])(\$?)([A-Z]{1,5})(?![A-Za-z])")


def extract_direct_tickers(text: str) -> set[str]:
    tickers: set[str] = set()
    for match in TICKER_RE.finditer(text):
        prefix, ticker = match.groups()
        if ticker in COMMON_FALSE_TICKERS:
            continue
        if prefix == "$" or ticker in KNOWN_TICKERS:
            tickers.add(ticker)
    return tickers


def map_text_to_tickers(text: str, themes: list[str] | None = None) -> dict[str, set[str]]:
    reasons: dict[str, set[str]] = defaultdict(set)
    for ticker in extract_direct_tickers(text):
        reasons[ticker].add("direct ticker mention")

    lowered = text.lower()
    for company, ticker in COMPANY_TO_TICKER.items():
        if company in lowered:
            reasons[ticker].add(f"company mention: {company}")

    for theme in themes or []:
        for ticker in THEME_TO_TICKERS.get(theme, []):
            reasons[ticker].add(f"theme mapping: {theme}")

    return dict(reasons)
