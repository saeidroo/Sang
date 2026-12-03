"""Historical-only source catalog and fallback planner for Storm Genesis.

This module never fetches data. It identifies documented archive providers and
builds a per-lesson acquisition plan while preserving source independence.
"""
from __future__ import annotations

import re
from typing import Any

VERSION = "storm-genesis-source-catalog-v1"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Provider capabilities are deliberately conservative. A listed provider is a
# possible historical source, not proof that a particular symbol/date exists.
PROVIDERS = {
    "binance_vision": {
        "label": "Binance Vision",
        "domains": ("ohlcv", "trades", "book_depth", "derivatives"),
        "datasets": ("spot_klines", "spot_agg_trades", "usdm_klines",
                     "usdm_agg_trades", "usdm_funding", "usdm_metrics",
                     "bookdepth"),
        "access": "public_archive",
        "integrity": "publisher_checksum_available",
        "coverage": "varies_by_market_symbol_interval_and_archive_start",
        "limits": ("bookdepth_is_banded_not_raw_l2", "historical_universe_membership_not_guaranteed"),
    },
    "bybit_public_archive": {
        "label": "Bybit public historical archive",
        "domains": ("trades", "data_quality", "venue_integrity"),
        "datasets": ("spot_trades", "linear_trades", "inverse_trades"),
        "access": "public_archive",
        "integrity": "local_sha256_required",
        "coverage": "varies_by_instrument_and_archive",
        "limits": ("verify_schema_and_instrument_identity_per_archive",
                   "trade_archive_only_no_ohlcv_or_orderbook_adapter",
                   "execution_timestamp_is_not_receive_time"),
    },
    "tardis_csv": {
        "label": "Tardis downloadable historical CSV",
        "domains": ("trades", "order_book_l2", "quotes", "derivatives", "options", "liquidations"),
        "datasets": ("trades", "incremental_book_L2", "book_snapshot_25", "book_snapshot_5",
                     "quotes", "derivative_ticker", "options_chain", "liquidations"),
        "access": "monthly_sample_public_full_history_plan_dependent",
        "integrity": "local_sha256_required",
        "coverage": "exchange_symbol_channel_and_date_specific",
        "limits": ("files_split_by_local_arrival_date", "capture_order_must_be_preserved"),
    },
    "cryptostruct_archive": {
        "label": "CryptoStruct historical archive",
        "domains": ("trades", "order_book_l2", "execution"),
        "datasets": ("order_book_updates", "trades", "execution_events"),
        "access": "archive_or_user_supplied",
        "integrity": "local_sha256_required",
        "coverage": "depends_on_acquired_archive",
        "limits": ("schema_and_exchange_mapping_must_be_verified",),
    },
    "coingecko_historical": {
        "label": "CoinGecko historical market data",
        "domains": ("ohlcv", "market_cap", "market_breadth"),
        "datasets": ("daily_price", "market_cap", "volume", "asset_metadata"),
        "access": "api_export_plan_dependent",
        "integrity": "local_sha256_required_after_export",
        "coverage": "historical_depth_and_granularity_plan_dependent",
        "limits": ("aggregated_market_data_not_exchange_native_ticks",),
    },
    "coinpaprika_historical": {
        "label": "CoinPaprika historical data",
        "domains": ("ohlcv", "market_cap", "market_breadth", "token_supply"),
        "datasets": ("historical_ticker", "ohlcv", "coin_metadata", "coin_events"),
        "access": "api_export_plan_dependent",
        "integrity": "local_sha256_required_after_export",
        "coverage": "per_asset_first_data_and_plan_limits_apply",
        "limits": ("ohlcv_history_has_separate_plan_limits",),
    },
    "coinmetrics_community": {
        "label": "Coin Metrics Community",
        "domains": ("onchain", "network_activity", "reference_rates"),
        "datasets": ("asset_metrics", "reference_rates"),
        "access": "community_export",
        "integrity": "local_sha256_required_after_export",
        "coverage": "community_subset_and_metric_specific",
        "limits": ("community_history_and_asset_coverage_are_limited",),
    },
    "defillama_historical": {
        "label": "DefiLlama historical datasets",
        "domains": ("onchain", "protocol_tvl", "stablecoin_supply", "chain_tvl"),
        "datasets": ("protocol_historical_tvl", "chain_historical_tvl",
                     "stablecoin_historical_chart", "historical_token_prices"),
        "access": "public_api_export_plan_dependent",
        "integrity": "local_sha256_required_after_export",
        "coverage": "protocol_chain_metric_and_endpoint_specific",
        "limits": ("tvl_is_not_exchange_flow_or_wallet_ownership",),
    },
    "fred_alfred": {
        "label": "FRED / ALFRED historical macro series",
        "domains": ("macro", "rates", "inflation", "liquidity"),
        "datasets": ("series_observations", "release_vintages"),
        "access": "api_key_or_manual_csv_export",
        "integrity": "local_sha256_required_after_export",
        "coverage": "series_specific",
        "limits": ("use_vintage_as_of_decision_time_to_avoid_revision_leakage",),
    },
    "gdelt_archive": {
        "label": "GDELT historical news/event archive",
        "domains": ("news_events", "geopolitical_events"),
        "datasets": ("events", "global_knowledge_graph", "document_metadata"),
        "access": "public_archive",
        "integrity": "local_sha256_required_after_download",
        "coverage": "global_news_coverage_from_2017_with_language_and_source_bias",
        "limits": ("event_context_only_not_a_complete_crypto_news_archive",),
    },
    "alternative_me_fng_archive": {
        "label": "Alternative.me Fear & Greed historical export",
        "domains": ("market_sentiment",),
        "datasets": ("fear_greed_history",),
        "access": "historical_export_required",
        "integrity": "local_sha256_required_after_export",
        "coverage": "only_if_historical_rows_are_present_in_archive",
        "limits": ("index_is_not_raw_social_sentiment_or_news_sentiment",),
    },
    "offline_news_archive": {
        "label": "User-supplied archived publisher/news records",
        "domains": ("news_articles", "scheduled_events"),
        "datasets": ("rss_article_archive", "publisher_article_archive", "calendar_snapshot_archive"),
        "access": "user_supplied_archive",
        "integrity": "local_sha256_required",
        "coverage": "depends_on_archived_publishers_and_capture_period",
        "limits": ("publication_time_and_first_seen_time_must_remain_separate",),
    },
    "offline_portfolio_archive": {
        "label": "User-supplied historical portfolio snapshot",
        "domains": ("portfolio_exposure",),
        "datasets": ("portfolio_weights_snapshot",),
        "access": "user_supplied_archive",
        "integrity": "local_sha256_required",
        "coverage": "only_actual_timestamped_portfolio_snapshots",
        "limits": ("public_market_data_cannot_replace_actual_portfolio_weights",),
    },
    "offline_social_archive": {
        "label": "User-supplied historical social/community archive",
        "domains": ("crowd_sentiment",),
        "datasets": ("timestamped_posts", "author_metadata", "bot_review_labels"),
        "access": "user_supplied_archive",
        "integrity": "local_sha256_required",
        "coverage": "depends_on_archived_platforms_and_capture_period",
        "limits": ("follower_counts_and_bot_labels_must_be_point_in_time",),
    },
    "offline_tokenomics_archive": {
        "label": "User-supplied historical tokenomics and unlock archive",
        "domains": ("token_supply", "token_unlocks"),
        "datasets": ("supply_snapshots", "vesting_schedule_versions", "unlock_events"),
        "access": "user_supplied_archive",
        "integrity": "local_sha256_required",
        "coverage": "only_timestamped_versions_available_at_decision_time",
        "limits": ("current_schedule_must_not_be_backfilled_as_historical_truth",),
    },
    "offline_historical_universe_archive": {
        "label": "User-supplied historical asset-universe snapshots",
        "domains": ("market_breadth", "historical_universe"),
        "datasets": ("dated_asset_membership", "delisted_asset_registry"),
        "access": "user_supplied_archive",
        "integrity": "local_sha256_required",
        "coverage": "only_actual_dated_membership_snapshots",
        "limits": ("current_universe_is_not_a_valid_substitute_for_historical_membership",),
    },
    "offline_chain_transfer_archive": {
        "label": "User-supplied historical on-chain transfer archive",
        "domains": ("onchain", "capital_flow"),
        "datasets": ("chain_transfers", "exchange_label_snapshots"),
        "access": "user_supplied_archive",
        "integrity": "local_sha256_required",
        "coverage": "chain_and_address_label_specific",
        "limits": ("wallet_ownership_and_exchange_labels_are_not_assumed",),
    },
    "offline_economic_calendar_archive": {
        "label": "User-supplied historical economic calendar snapshots",
        "domains": ("macro", "scheduled_events"),
        "datasets": ("economic_calendar_snapshots", "event_revision_history"),
        "access": "user_supplied_archive",
        "integrity": "local_sha256_required",
        "coverage": "only_archived_versions_with_first_seen_time",
        "limits": ("scheduled_time_and_first_seen_time_must_remain_separate",),
    },
}

# Ordered fallbacks are alternatives, not data to concatenate into one series.
LESSON_SOURCES = {
    1: ("trades", ("tardis_csv", "cryptostruct_archive", "bybit_public_archive", "binance_vision")),
    2: ("ohlcv", ("binance_vision", "coingecko_historical", "coinpaprika_historical")),
    3: ("ohlcv", ("binance_vision", "coingecko_historical", "coinpaprika_historical")),
    4: ("ohlcv", ("binance_vision", "coingecko_historical", "coinpaprika_historical")),
    5: ("ohlcv", ("binance_vision", "coingecko_historical")),
    6: ("ohlcv", ("binance_vision", "coingecko_historical")),
    7: ("ohlcv", ("binance_vision", "coingecko_historical")),
    8: ("order_book_l2", ("tardis_csv", "cryptostruct_archive", "binance_vision")),
    9: ("derivatives", ("binance_vision", "tardis_csv")),
    10: ("market_breadth", ("offline_historical_universe_archive", "coingecko_historical", "coinpaprika_historical", "binance_vision")),
    11: ("ohlcv", ("binance_vision", "coingecko_historical")),
    12: ("ohlcv", ("binance_vision", "coingecko_historical")),
    13: ("book_depth", ("binance_vision", "tardis_csv", "cryptostruct_archive")),
    14: ("derivatives", ("binance_vision", "tardis_csv")),
    15: ("data_quality", ("binance_vision", "bybit_public_archive", "tardis_csv", "coingecko_historical")),
    16: ("news_events", ("gdelt_archive", "offline_news_archive")),
    17: ("market_sentiment", ("alternative_me_fng_archive", "offline_social_archive")),
    18: ("token_supply", ("offline_tokenomics_archive", "coinmetrics_community")),
    19: ("execution", ("tardis_csv", "cryptostruct_archive", "binance_vision")),
    20: ("internal_coordination", ()),
    21: ("ohlcv", ("binance_vision", "coingecko_historical")),
    22: ("venue_integrity", ("tardis_csv", "bybit_public_archive", "binance_vision")),
    23: ("onchain", ("coinmetrics_community", "defillama_historical", "offline_chain_transfer_archive")),
    24: ("historical_validation", ("binance_vision", "coingecko_historical")),
    25: ("internal_coordination", ()),
    26: ("ohlcv", ("binance_vision", "coingecko_historical", "coinpaprika_historical")),
    27: ("ohlcv", ("binance_vision", "coingecko_historical")),
    28: ("market_breadth", ("offline_historical_universe_archive", "coingecko_historical", "coinpaprika_historical", "binance_vision")),
    29: ("portfolio_exposure", ("offline_portfolio_archive",)),
    30: ("internal_coordination", ()),
    31: ("trades", ("binance_vision", "bybit_public_archive", "tardis_csv", "cryptostruct_archive")),
    32: ("ohlcv", ("binance_vision", "coingecko_historical")),
    33: ("market_cap", ("coingecko_historical", "coinpaprika_historical", "binance_vision")),
    34: ("venue_integrity", ("tardis_csv", "bybit_public_archive", "binance_vision")),
    35: ("internal_coordination", ()),
    36: ("derivatives", ("binance_vision", "tardis_csv")),
    37: ("options", ("tardis_csv",)),
    38: ("order_book_l2", ("tardis_csv", "cryptostruct_archive")),
    39: ("derivatives", ("binance_vision", "tardis_csv")),
    40: ("internal_coordination", ()),
    41: ("liquidations", ("tardis_csv",)),
    42: ("derivatives", ("binance_vision", "tardis_csv")),
    43: ("order_book_l2", ("tardis_csv", "cryptostruct_archive")),
    44: ("trades", ("tardis_csv", "bybit_public_archive", "binance_vision")),
    45: ("internal_coordination", ()),
    46: ("ohlcv", ("binance_vision", "coingecko_historical")),
    47: ("derivatives", ("binance_vision", "tardis_csv")),
    48: ("derived_evidence", ()),
    49: ("trades", ("tardis_csv", "cryptostruct_archive", "bybit_public_archive", "binance_vision")),
    50: ("internal_coordination", ()),
    51: ("derivatives", ("tardis_csv", "binance_vision")),
    52: ("macro", ("fred_alfred", "offline_economic_calendar_archive")),
    53: ("internal_coordination", ()),
    54: ("scheduled_events", ("offline_economic_calendar_archive", "fred_alfred")),
    55: ("internal_coordination", ()),
    56: ("news_articles", ("offline_news_archive",)),
    57: ("news_articles", ("offline_news_archive",)),
    58: ("news_articles", ("offline_news_archive",)),
    59: ("ohlcv", ("binance_vision", "coingecko_historical")),
    60: ("internal_coordination", ()),
    61: ("news_articles", ("offline_news_archive",)),
    62: ("news_articles", ("offline_news_archive",)),
    63: ("news_articles", ("offline_news_archive",)),
    64: ("news_articles", ("offline_news_archive",)),
}



# Dataset compatibility is checked separately from provider membership. A
# provider can publish several data families; that does not make every family
# valid evidence for every lesson.
DOMAIN_DATASET_ALLOWLIST = {
    "ohlcv": {"spot_klines", "usdm_klines", "daily_price", "ohlcv", "historical_ticker"},
    "trades": {"spot_agg_trades", "usdm_agg_trades", "trades",
               "spot_trades", "linear_trades", "inverse_trades"},
    "order_book_l2": {"incremental_book_L2", "book_snapshot_25", "book_snapshot_5",
                      "order_book_updates"},
    "book_depth": {"bookdepth", "incremental_book_L2", "book_snapshot_25",
                   "book_snapshot_5", "order_book_updates"},
    "derivatives": {"usdm_funding", "usdm_metrics", "funding", "open_interest",
                    "liquidations", "derivative_ticker"},
    "market_breadth": {"dated_asset_membership", "delisted_asset_registry",
                       "daily_price", "market_cap", "historical_ticker"},
    "news_events": {"events", "global_knowledge_graph", "document_metadata"},
    "market_sentiment": {"fear_greed_history", "timestamped_posts"},
    "token_supply": {"supply_snapshots", "asset_metrics"},
    "execution": {"execution_events", "trades", "spot_agg_trades", "usdm_agg_trades"},
    "venue_integrity": {"trades", "incremental_book_L2", "book_snapshot_25",
                        "book_snapshot_5", "spot_agg_trades", "usdm_agg_trades",
                        "spot_trades", "linear_trades", "inverse_trades",
                        "spot_klines", "usdm_klines", "bookdepth"},
    "portfolio_exposure": {"portfolio_weights_snapshot"},
    "onchain": {"asset_metrics", "protocol_historical_tvl", "chain_historical_tvl",
                "stablecoin_historical_chart", "chain_transfers", "exchange_label_snapshots"},
    "historical_validation": {"spot_klines", "usdm_klines", "daily_price", "ohlcv",
                              "historical_ticker"},
    "market_cap": {"market_cap", "historical_ticker"},
    "options": {"options_chain"},
    "liquidations": {"liquidations"},
    "macro": {"series_observations", "release_vintages",
              "economic_calendar_snapshots", "event_revision_history"},
    "scheduled_events": {"economic_calendar_snapshots", "event_revision_history",
                         "series_observations"},
    "news_articles": {"rss_article_archive", "publisher_article_archive"},
    "data_quality": {"spot_klines", "usdm_klines", "daily_price", "ohlcv",
                     "historical_ticker", "spot_agg_trades", "usdm_agg_trades",
                     "spot_trades", "linear_trades", "inverse_trades"},
    "capital_flow": {"chain_transfers", "exchange_label_snapshots"},
    "news_event_context": {"events", "global_knowledge_graph", "document_metadata"},
}


LESSON_AUXILIARY_SOURCES = {
    # Lesson 13 evaluates book depth and capital-flow evidence as separate inputs.
    13: (("capital_flow", ("offline_chain_transfer_archive",)),),
    # GDELT is event/news context, never a substitute for macro series or calendars.
    52: (("news_event_context", ("gdelt_archive",)),),
}


def build_historical_source_plan(lesson_ids: Any = None) -> dict:
    """Return ordered historical provider fallbacks; never downloads or calls APIs."""
    if lesson_ids is None:
        requested = list(range(1, 65))
    elif isinstance(lesson_ids, (list, tuple, set)):
        requested = list(lesson_ids)
    else:
        return {"status": "invalid_request", "reason": "lesson_ids_must_be_sequence",
                "version": VERSION, "mode": "HISTORICAL_DATA_ONLY"}

    if any(isinstance(x, bool) or not isinstance(x, int) or x not in LESSON_SOURCES
           for x in requested):
        return {"status": "invalid_request", "reason": "unknown_or_invalid_lesson_id",
                "version": VERSION, "mode": "HISTORICAL_DATA_ONLY"}

    lessons = []
    for lesson_id in sorted(set(requested)):
        domain, provider_ids = LESSON_SOURCES[lesson_id]
        lessons.append({
            "lesson_id": lesson_id,
            "domain": domain,
            "provider_ids": list(provider_ids),
            "provider_count": len(provider_ids),
            "status": "internal_only" if not provider_ids else "archive_sources_catalogued",
            "providers": [
                {"provider_id": provider_id, **PROVIDERS[provider_id],
                 "compatible_dataset_ids": sorted(
                     set(PROVIDERS[provider_id]["datasets"])
                     & DOMAIN_DATASET_ALLOWLIST.get(domain, set())
                 )}
                for provider_id in provider_ids
            ],
            "auxiliary_sources": [
                {"domain": aux_domain, "provider_ids": list(aux_provider_ids),
                 "providers": [{"provider_id": provider_id, **PROVIDERS[provider_id],
                                "compatible_dataset_ids": sorted(
                                    set(PROVIDERS[provider_id]["datasets"])
                                    & DOMAIN_DATASET_ALLOWLIST.get(aux_domain, set())
                                )}
                               for provider_id in aux_provider_ids]}
                for aux_domain, aux_provider_ids in LESSON_AUXILIARY_SOURCES.get(lesson_id, ())
            ],
            "merge_policy": "never_merge_incompatible_sources_into_one_series",
        })
    return {
        "version": VERSION,
        "mode": "HISTORICAL_DATA_ONLY",
        "live_fetch_enabled": False,
        "automatic_provider_claim": False,
        "lesson_count": len(lessons),
        "lessons": lessons,
        "score": None,
        "verdict": "UNKNOWN",
    }


def validate_archive_manifest(manifest: Any) -> dict:
    """Validate metadata for a locally stored archive before lesson adapters consume it."""
    if not isinstance(manifest, dict):
        return {"status": "invalid_data", "reason": "manifest_must_be_object"}
    provider_id = manifest.get("provider_id")
    dataset_id = manifest.get("dataset_id")
    local_path = manifest.get("local_path")
    checksum = manifest.get("sha256")
    start_ms, end_ms = manifest.get("coverage_start_ms"), manifest.get("coverage_end_ms")
    observed_ms, available_ms = manifest.get("observed_at_ms"), manifest.get("available_at_ms")
    record_count = manifest.get("record_count")
    if not isinstance(provider_id, str) or provider_id not in PROVIDERS:
        return {"status": "invalid_data", "reason": "unknown_provider"}
    if not isinstance(dataset_id, str) or dataset_id not in PROVIDERS[provider_id]["datasets"]:
        return {"status": "invalid_data", "reason": "unsupported_provider_dataset"}
    if (not isinstance(local_path, str) or not local_path.strip()
            or "://" in local_path):
        return {"status": "invalid_data", "reason": "local_archive_path_required"}
    if not isinstance(checksum, str) or not SHA256_RE.fullmatch(checksum.lower()):
        return {"status": "invalid_data", "reason": "valid_sha256_required"}
    numeric = (start_ms, end_ms, observed_ms, available_ms, record_count)
    if any(isinstance(x, bool) or not isinstance(x, int) or x <= 0 for x in numeric):
        return {"status": "invalid_data", "reason": "positive_manifest_times_and_count_required"}
    if end_ms < start_ms or observed_ms < end_ms or available_ms < observed_ms:
        return {"status": "invalid_data", "reason": "manifest_chronology_invalid"}
    if manifest.get("data_mode") != "historical_archive":
        return {"status": "invalid_data", "reason": "historical_archive_only"}
    if not isinstance(manifest.get("timezone"), str) or not manifest["timezone"].strip():
        return {"status": "invalid_data", "reason": "timezone_required"}
    if not isinstance(manifest.get("source_id"), str) or not manifest["source_id"].strip():
        return {"status": "invalid_data", "reason": "source_identity_required"}
    availability_model = manifest.get("record_availability_model")
    if not isinstance(availability_model, str) or not availability_model.strip():
        return {"status": "invalid_data", "reason": "record_availability_model_required"}
    return {
        "status": "available",
        "provider_id": provider_id,
        "dataset_id": dataset_id,
        "source_id": manifest["source_id"],
        "sha256": checksum.lower(),
        "record_count": record_count,
        "coverage_start_ms": start_ms,
        "coverage_end_ms": end_ms,
        "observed_at_ms": observed_ms,
        "available_at_ms": available_ms,
        "record_availability_model": availability_model,
        "source_vintage_status": manifest.get("source_vintage_status", "unknown"),
        "historical_only": True,
    }


def resolve_historical_archive_fallback(
    lesson_id: Any, manifests: Any, *, coverage_start_ms: int,
    coverage_end_ms: int, decision_time_ms: int, allowed_dataset_ids: Any = None,
) -> dict:
    """Choose the first usable provider archive in lesson priority order.

    This resolves metadata only; it does not download, open, hash, or merge files.
    The caller must verify archive bytes against the declared SHA-256 before
    passing records to a lesson adapter.
    """
    if (isinstance(lesson_id, bool) or not isinstance(lesson_id, int)
            or lesson_id not in LESSON_SOURCES or not isinstance(manifests, (list, tuple))
            or any(isinstance(v, bool) or not isinstance(v, int) or v <= 0
                   for v in (coverage_start_ms, coverage_end_ms, decision_time_ms))
            or coverage_end_ms < coverage_start_ms):
        return {"status": "invalid_request", "reason": "invalid_fallback_request",
                "mode": "HISTORICAL_DATA_ONLY"}
    if allowed_dataset_ids is not None and (
            not isinstance(allowed_dataset_ids, (list, tuple, set))
            or not allowed_dataset_ids
            or any(not isinstance(x, str) or not x.strip() for x in allowed_dataset_ids)):
        return {"status": "invalid_request", "reason": "invalid_dataset_allowlist",
                "mode": "HISTORICAL_DATA_ONLY"}

    domain, provider_order = LESSON_SOURCES[lesson_id]
    if not provider_order:
        return {"status": "internal_only", "lesson_id": lesson_id,
                "domain": domain, "provider_ids": [], "selected": None}
    rejected = []
    for rank, provider_id in enumerate(provider_order, start=1):
        candidates = []
        for manifest in manifests:
            if not isinstance(manifest, dict) or manifest.get("provider_id") != provider_id:
                continue
            checked = validate_archive_manifest(manifest)
            if checked.get("status") != "available":
                rejected.append({"provider_id": provider_id,
                                 "reason": checked.get("reason", "invalid_manifest")})
                continue
            if (allowed_dataset_ids is not None
                    and manifest.get("dataset_id") not in allowed_dataset_ids):
                rejected.append({"provider_id": provider_id, "reason": "dataset_not_allowed"})
                continue
            compatible_datasets = DOMAIN_DATASET_ALLOWLIST.get(domain, set())
            if manifest.get("dataset_id") not in compatible_datasets:
                rejected.append({"provider_id": provider_id,
                                 "reason": "dataset_not_compatible_with_lesson_domain"})
                continue
            if (checked["coverage_start_ms"] > coverage_start_ms
                    or checked["coverage_end_ms"] < coverage_end_ms):
                rejected.append({"provider_id": provider_id, "reason": "coverage_window_not_satisfied"})
                continue
            # Archive retrieval time is not the same as when each historical
            # record became knowable. A later-downloaded archive may be replayed
            # retrospectively, but adapters must filter every row by its own
            # record_availability_model and the requested decision cutoff.
            candidates.append(manifest)
        if candidates:
            selected = min(candidates, key=lambda x: (
                x["available_at_ms"], x["local_path"], x["sha256"]
            ))
            return {
                "status": "available",
                "lesson_id": lesson_id,
                "domain": domain,
                "selected_provider_id": provider_id,
                "fallback_rank": rank,
                "selected_manifest": validate_archive_manifest(selected),
                "local_path": selected["local_path"],
                "source_id": selected["source_id"],
                "provider_independence": "not_verified",
                "archive_acquired_after_decision": (
                    selected["observed_at_ms"] > decision_time_ms
                    or selected["available_at_ms"] > decision_time_ms
                ),
                "record_availability_model": selected["record_availability_model"],
                "point_in_time_filter_required": True,
                "source_vintage_status": selected.get("source_vintage_status", "unknown"),
                "merge_policy": "single_provider_archive_selected_no_cross_provider_merge",
                "rejected_candidates": rejected,
                "mode": "HISTORICAL_DATA_ONLY",
            }
    return {
        "status": "unavailable",
        "lesson_id": lesson_id,
        "domain": domain,
        "attempted_provider_ids": list(provider_order),
        "rejected_candidates": rejected,
        "reason": "no_valid_archive_covers_requested_window_as_of_decision",
        "mode": "HISTORICAL_DATA_ONLY",
    }
