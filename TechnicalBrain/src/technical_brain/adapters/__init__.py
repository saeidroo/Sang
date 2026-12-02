"""Historical source adapters for the independent TechnicalBrain.

Adapters return normalized requests with provider provenance and never connect
to the main TradingSignalAIPro application.
"""
from .binance import BinanceFetchResult, BinanceProviderError, fetch_binance_spot_ohlcv
from .bybit import BybitFetchResult, BybitProviderError, fetch_bybit_ohlcv
from .standard import AdaptationResult, adapt_standard_rows

__all__ = [
    "AdaptationResult",
    "BinanceFetchResult",
    "BinanceProviderError",
    "BybitFetchResult",
    "BybitProviderError",
    "adapt_standard_rows",
    "fetch_binance_spot_ohlcv",
    "fetch_bybit_ohlcv",
]
