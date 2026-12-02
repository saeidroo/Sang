"""Free historical data-source catalog for Storm Genesis.

This module is a registry only: it does not make network requests, claim a provider
is connected, or enable live ingestion. Adapters must preserve source provenance,
instrument identity, timezone, coverage, and row-level availability timestamps.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Iterable


@dataclass(frozen=True)
class FreeSource:
    provider_id: str
    domain: str
    access: str
    datasets: tuple[str, ...]
    auth: str
    history: str
    limitations: tuple[str, ...]
    official_url: str


SOURCES: tuple[FreeSource, ...] = (
    FreeSource("binance_vision", "ohlcv_trades_derivatives", "free_public_archive",
               ("spot_klines", "spot_trades", "futures_klines", "funding_rates", "open_interest", "liquidations"),
               "none", "bulk_historical_files",
               ("Verify archive checksum and symbol/market type.", "Handle timestamp precision changes by file era.",
                "Historical availability differs by dataset."),
               "https://data.binance.vision/"),
    FreeSource("bybit_public_archive", "ohlcv_derivatives", "free_public_archive",
               ("spot_klines", "linear_klines", "inverse_klines", "trades", "funding_rates"),
               "none_for_public_archives", "bulk_historical_files",
               ("Confirm archive coverage per symbol and contract.", "Do not infer missing candles from trade gaps."),
               "https://public.bybit.com/"),
    FreeSource("okx_public_market_data", "ohlcv_derivatives", "free_public",
               ("candles", "trades", "funding_rate", "open_interest"),
               "none_for_public_market_data", "public_historical_endpoints_and_downloads",
               ("Endpoint history windows and pagination limits apply.", "Archive and endpoint availability varies."),
               "https://www.okx.com/docs-v5/en/"),
    FreeSource("kraken_ohlcvt_archive", "ohlcv_trades", "free_public_archive",
               ("ohlcvt_1m", "ohlcvt_5m", "ohlcvt_15m", "ohlcvt_1h", "ohlcvt_4h", "ohlcvt_12h", "ohlcvt_1d"),
               "none", "full_market_history_plus_quarterly_updates",
               ("CSV rows have no header; parse the documented seven-column order.",
                "Only intervals with trades are present; preserve gaps rather than zero-fill.",
                "Use the archive manifest and published checksums."),
               "https://support.kraken.com/articles/360047124832-downloadable-historical-ohlcvt-open-high-low-close-volume-trades-data"),
    FreeSource("kraken_trade_archive", "trades_orderflow", "free_public_archive",
               ("historical_time_and_sales",),
               "none", "full_market_history_plus_quarterly_updates",
               ("Preserve exact trade timestamps, side/type fields, and trade IDs.",
                "Do not infer aggressor side where the source does not provide it."),
               "https://support.kraken.com/articles/360047543791-downloadable-historical-market-data-time-and-sales-"),
    FreeSource("okx_historical_archive", "ohlcv_trades_derivatives_orderbook", "free_public_archive",
               ("historical_trades", "candles", "funding_rates", "l2_orderbook", "borrowing_rates"),
               "none_for_downloads", "dataset_specific_since_2021_to_2023",
               ("Each dataset has a different start date and timezone convention.",
                "Check the market-data page for current coverage before importing.",
                "Do not align UTC+8 datasets as UTC without explicit conversion."),
               "https://www.okx.com/historical-data"),
    FreeSource("coinmarketcap_basic", "market_metadata_rankings", "free_tier_rate_limited",
               ("historical_quotes_daily", "historical_quotes_intraday_limited", "historical_rankings", "metadata"),
               "free_api_key_or_keyless_subset", "plan_and_endpoint_dependent",
               ("Basic tier has 15,000 monthly credits and 50 requests/minute.",
                "One-year daily and one-month intraday quote history; endpoint access differs.",
                "Do not assume historical OHLCV is included in Basic."),
               "https://coinmarketcap.com/api/pricing/"),
    FreeSource("kraken_public", "ohlcv_trades", "free_public",
               ("ohlc", "trades", "spreads"),
               "none", "public_api_limited_history",
               ("OHLC endpoint returns a limited recent window; not a full long-term archive.",
                "Use only for its actual available coverage."),
               "https://docs.kraken.com/api/"),
    FreeSource("coinbase_exchange_public", "ohlcv_trades", "free_public",
               ("candles", "trades", "product_metadata"),
               "none", "public_api_limited_history",
               ("Candle request limits apply; paginate only where supported.",
                "Do not treat current product metadata as historical listing metadata."),
               "https://docs.cdp.coinbase.com/exchange/reference/exchangerestapi_getproductcandles"),
    FreeSource("coingecko_demo", "ohlcv_market_metadata", "free_tier_rate_limited",
               ("market_chart", "historical_market_data", "market_metadata"),
               "demo_key_or_plan_dependent", "asset_and_plan_dependent",
               ("Free-tier rate limits and history granularity apply.",
                "Do not synthesize OHLC from close-only series."),
               "https://docs.coingecko.com/"),
    FreeSource("coinpaprika_free", "ohlcv_market_metadata", "free_tier_rate_limited",
               ("historical_ohlcv", "tickers", "coin_metadata"),
               "plan_dependent", "asset_and_plan_dependent",
               ("Free plan has endpoint, interval, and history restrictions.",
                "Check whether requested candle fields are actually present."),
               "https://docs.coinpaprika.com/"),
    FreeSource("coinmetrics_community", "onchain_network", "free_community_subset",
               ("network_metrics", "asset_metrics"),
               "none_for_community_subset", "metric_dependent",
               ("Community edition is a limited metric/asset subset.",
                "Metric definitions and units must be retained."),
               "https://docs.coinmetrics.io/"),
    FreeSource("defillama", "defi_stablecoin_tvl", "free_public",
               ("protocol_tvl", "chain_tvl", "stablecoin_supply", "historical_protocol_tvl"),
               "none_for_public_endpoints", "endpoint_dependent",
               ("TVL is not exchange order flow or proof of token transfers.",
                "Respect endpoint-specific history and granularity."),
               "https://defillama.com/docs/api"),
    FreeSource("mempool_space", "bitcoin_onchain", "free_public_rate_limited",
               ("fee_estimates", "mempool_stats", "block_height", "block_timestamps"),
               "none", "recent_and_chain_history_endpoint_dependent",
               ("Bitcoin-only; not a general crypto on-chain provider.",
                "Historical endpoint depth varies; do not assume complete archival coverage."),
               "https://mempool.space/docs/api"),
    FreeSource("blockchain_com_charts", "bitcoin_onchain_macro", "free_public",
               ("bitcoin_network_charts", "market_price_series"),
               "none", "chart_dependent",
               ("Chart series are aggregate indicators, not per-wallet transaction history.",
                "Preserve chart units and sampling interval."),
               "https://www.blockchain.com/explorer/api"),
    FreeSource("fred_alfred", "macro_rates_economics", "free_key_required",
               ("policy_rates", "yields", "inflation", "employment", "dollar_indices", "vintages"),
               "free_api_key", "long_historical_series_with_vintage_metadata",
               ("Use ALFRED vintage dates to avoid revision leakage.",
                "Observation date is not necessarily publication/availability date."),
               "https://fred.stlouisfed.org/docs/api/fred/"),
    FreeSource("ecb_data", "macro_fx_rates", "free_public",
               ("policy_rates", "exchange_rates", "yield_curves", "monetary_statistics"),
               "none", "series_dependent",
               ("Respect release timestamps and series-specific calendars.",
                "Do not equate reference period with publication time."),
               "https://data.ecb.europa.eu/help/api/overview"),
    FreeSource("world_bank_data", "macro_economics", "free_public",
               ("macro_indicators", "country_economic_series"),
               "none", "indicator_dependent",
               ("Many indicators are low-frequency and revised.",
                "Not a substitute for intraday market data."),
               "https://datahelpdesk.worldbank.org/knowledgebase/topics/125589-developer-information"),
    FreeSource("cftc_cot", "positioning", "free_public",
               ("commitments_of_traders",),
               "none", "weekly_historical_reports",
               ("Weekly futures positioning; categories and report dates matter.",
                "Not crypto spot positioning unless the instrument is explicitly covered."),
               "https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm"),
    FreeSource("gdelt", "news_events", "free_public",
               ("global_news_events", "event_mentions"),
               "none", "historical_archive",
               ("Event records are not a complete licensed news archive.",
                "Use first-seen/publication timestamps; event date alone is insufficient."),
               "https://www.gdeltproject.org/"),
    FreeSource("alternative_me_fng", "sentiment", "free_public",
               ("fear_greed_index",),
               "none", "available_series_dependent",
               ("Single aggregate sentiment indicator; not social-post evidence.",
                "Preserve original publication timestamp and methodology version."),
               "https://alternative.me/crypto/fear-and-greed-index/"),
    FreeSource("rss_offline_archive", "news", "free_local_archive",
               ("publisher_rss_items",),
               "none_for_local_files", "only_as_archived_by_user",
               ("RSS feeds are not guaranteed complete historical archives.",
                "Require original published_at and first_seen_at where available."),
               "https://www.rssboard.org/"),
    FreeSource("user_offline_social_archive", "social", "free_local_archive",
               ("timestamped_social_posts",),
               "none_for_local_files", "only_as_archived_by_user",
               ("No posts may be fabricated or reconstructed from current pages.",
                "Require post timestamp, capture timestamp, platform, and source ID."),
               "https://www.gdeltproject.org/"),
    FreeSource("user_offline_tokenomics_archive", "tokenomics", "free_local_archive",
               ("supply_snapshots", "vesting_schedules", "unlock_events", "listing_events"),
               "none_for_local_files", "only_as_archived_by_user",
               ("Require version/effective timestamps and source provenance.",
                "Current tokenomics pages cannot be backdated as historical truth."),
               "https://www.coingecko.com/"),
)


def get_free_sources(domain: str | None = None) -> list[dict]:
    """Return registry entries; this function never performs network access."""
    normalized = domain.strip().lower() if isinstance(domain, str) else None
    return [
        asdict(source)
        for source in SOURCES
        if normalized is None or normalized in source.domain.split("_") or normalized == source.domain
    ]


def source_ids_by_domain() -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for source in SOURCES:
        result.setdefault(source.domain, []).append(source.provider_id)
    return result


def validate_source_selection(provider_ids: Iterable[str]) -> tuple[bool, list[str]]:
    """Validate identifiers without asserting that providers are reachable."""
    if isinstance(provider_ids, (str, bytes)):
        return False, ["provider_ids_must_be_an_iterable_of_ids"]
    try:
        selected = list(provider_ids)
    except TypeError:
        return False, ["provider_ids_must_be_iterable"]
    known = {source.provider_id for source in SOURCES}
    errors = []
    for provider_id in selected:
        if not isinstance(provider_id, str) or provider_id not in known:
            errors.append(f"unknown_provider:{provider_id!r}")
    return not errors, errors


if __name__ == "__main__":
    import json
    print(json.dumps(get_free_sources(), ensure_ascii=False, indent=2))
