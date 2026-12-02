"""Historical source adapters for the independent TechnicalBrain."""
from .binance import BinanceFetchResult, BinanceProviderError, fetch_binance_spot_ohlcv
from .bybit import BybitFetchResult, BybitProviderError, fetch_bybit_ohlcv
from .mexc import MEXCFetchResult, MEXCProviderError, fetch_mexc_spot_ohlcv
from .kucoin import KuCoinFetchResult, KuCoinProviderError, fetch_kucoin_spot_ohlcv
from .gate import GateFetchResult, GateProviderError, fetch_gate_spot_ohlcv
from .bitget import BitgetFetchResult, BitgetProviderError, fetch_bitget_spot_history_ohlcv
from .kraken import KrakenFetchResult, KrakenProviderError, fetch_kraken_spot_ohlcv
from .coinbase import CoinbaseFetchResult, CoinbaseProviderError, fetch_coinbase_spot_ohlcv
from .htx import HTXFetchResult, HTXProviderError, fetch_htx_spot_ohlcv
from .bitfinex import BitfinexFetchResult, BitfinexProviderError, fetch_bitfinex_spot_ohlcv
from .bingx import BingXFetchResult, BingXProviderError, fetch_bingx_spot_ohlcv
from .lbank import LBankFetchResult, LBankProviderError, fetch_lbank_spot_ohlcv
from .nobitex import NobitexFetchResult, NobitexProviderError, fetch_nobitex_spot_ohlcv
from .okx import OKXFetchResult, OKXProviderError, fetch_okx_history_ohlcv
from .standard import AdaptationResult, adapt_standard_rows
from .fallback import ProviderAttempt, SourceFetchResult, SpotProvider, fetch_spot_ohlcv_with_fallback

__all__ = [
    "AdaptationResult",
    "ProviderAttempt",
    "SourceFetchResult",
    "SpotProvider",
    "fetch_spot_ohlcv_with_fallback",
    "BitgetFetchResult",
    "BitfinexFetchResult",
    "BitfinexProviderError",
    "BingXFetchResult",
    "BingXProviderError",
    "LBankFetchResult",
    "LBankProviderError",
    "NobitexFetchResult",
    "NobitexProviderError",
    "BitgetProviderError",
    "BinanceFetchResult",
    "BinanceProviderError",
    "BybitFetchResult",
    "BybitProviderError",
    "HTXFetchResult",
    "HTXProviderError",
    "GateFetchResult",
    "GateProviderError",
    "CoinbaseFetchResult",
    "CoinbaseProviderError",
    "KrakenFetchResult",
    "KrakenProviderError",
    "KuCoinFetchResult",
    "KuCoinProviderError",
    "MEXCFetchResult",
    "MEXCProviderError",
    "OKXFetchResult",
    "OKXProviderError",
    "adapt_standard_rows",
    "fetch_bitget_spot_history_ohlcv",
    "fetch_bitfinex_spot_ohlcv",
    "fetch_bingx_spot_ohlcv",
    "fetch_lbank_spot_ohlcv",
    "fetch_nobitex_spot_ohlcv",
    "fetch_binance_spot_ohlcv",
    "fetch_bybit_ohlcv",
    "fetch_htx_spot_ohlcv",
    "fetch_gate_spot_ohlcv",
    "fetch_coinbase_spot_ohlcv",
    "fetch_kraken_spot_ohlcv",
    "fetch_kucoin_spot_ohlcv",
    "fetch_mexc_spot_ohlcv",
    "fetch_okx_history_ohlcv",
]
