"""Market-data provider adapters.

Each provider wraps a specific data source (Finnhub, Alpha Vantage,
Marketstack, yfinance) and returns ``PartialMarketSnapshot`` objects.
The ``FieldMerger`` combines them into a single ``MergedSnapshot``.
"""

