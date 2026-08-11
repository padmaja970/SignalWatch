from __future__ import annotations

import re

THEME_PATTERNS: dict[str, list[str]] = {
    "AI chips": [r"\bAI chips?\b", r"\bGPU(s)?\b", r"Nvidia", r"AMD", r"semiconductor"],
    "AI software": [r"enterprise AI", r"Palantir", r"AI software", r"Copilot", r"cloud AI"],
    "AI infrastructure/data centers": [r"data centers?", r"power demand", r"AI infrastructure", r"Arista", r"server rack"],
    "copper/tariffs/critical minerals": [r"copper", r"tariff", r"critical minerals?", r"rare earths?", r"China export"],
    "oil/Iran/Hormuz": [r"Iran", r"Hormuz", r"oil prices?", r"crude", r"OPEC"],
    "defense/geopolitics": [r"defense", r"geopolitical", r"missile", r"Ukraine", r"NATO", r"military"],
    "biotech/FDA": [r"FDA", r"clinical trial", r"Phase [123]", r"drug approval", r"CRL", r"biotech"],
    "macro": [r"Treasury yields?", r"Federal Reserve|\bFed\b", r"jobs report", r"CPI", r"inflation"],
    "earnings": [r"earnings", r"guidance", r"revenue", r"EPS", r"premarket", r"after-hours"],
    "crypto/regulation": [r"crypto", r"bitcoin", r"stablecoin", r"SEC regulation"],
    "banking regulation": [r"banking regulation", r"capital rules", r"Basel", r"stress test"],
}


def classify_themes(text: str) -> list[str]:
    found: list[str] = []
    for theme, patterns in THEME_PATTERNS.items():
        if any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns):
            found.append(theme)
    return found
