from backend.learning.storm_genesis_source_catalog import (
    LESSON_SOURCES,
    LESSON_AUXILIARY_SOURCES,
    PROVIDERS,
    build_historical_source_plan,
    validate_archive_manifest,
    resolve_historical_archive_fallback,
)


def valid_manifest(**overrides):
    value = {
        "provider_id": "binance_vision",
        "dataset_id": "spot_klines",
        "local_path": "archives/binance/BTCUSDT-1d-2024-01.zip",
        "sha256": "a" * 64,
        "coverage_start_ms": 1704067200000,
        "coverage_end_ms": 1706745600000,
        "observed_at_ms": 1706745601000,
        "available_at_ms": 1706745602000,
        "record_count": 31,
        "data_mode": "historical_archive",
        "timezone": "UTC",
        "source_id": "binance_vision:spot:BTCUSDT:1d",
        "record_availability_model": "row_level_available_at_ms",
    }
    value.update(overrides)
    return value


def test_catalog_covers_all_64_lessons_and_provider_references_resolve():
    assert set(LESSON_SOURCES) == set(range(1, 65))
    for _, provider_ids in LESSON_SOURCES.values():
        assert all(provider_id in PROVIDERS for provider_id in provider_ids)
    for auxiliary in LESSON_AUXILIARY_SOURCES.values():
        assert all(provider_id in PROVIDERS
                   for _, provider_ids in auxiliary for provider_id in provider_ids)


def test_plan_exposes_multiple_historical_fallbacks_without_claiming_connection():
    plan = build_historical_source_plan([2, 8, 9, 13, 23, 37, 52])
    assert plan["mode"] == "HISTORICAL_DATA_ONLY"
    assert plan["live_fetch_enabled"] is False
    by_id = {row["lesson_id"]: row for row in plan["lessons"]}
    assert by_id[2]["provider_count"] >= 3
    assert by_id[8]["provider_ids"] == ["tardis_csv", "cryptostruct_archive", "binance_vision"]
    assert by_id[37]["provider_ids"] == ["tardis_csv"]
    assert by_id[13]["provider_ids"] == ["binance_vision", "tardis_csv", "cryptostruct_archive"]
    assert by_id[13]["auxiliary_sources"][0]["domain"] == "capital_flow"
    assert by_id[13]["auxiliary_sources"][0]["provider_ids"] == ["offline_chain_transfer_archive"]
    assert by_id[52]["auxiliary_sources"][0]["provider_ids"] == ["gdelt_archive"]
    assert all(row["merge_policy"] == "never_merge_incompatible_sources_into_one_series"
               for row in plan["lessons"])


def test_internal_lessons_do_not_get_fake_external_sources():
    plan = build_historical_source_plan([20, 25, 30, 35, 40, 45, 48, 50, 53, 55, 60])
    assert all(row["status"] in {"internal_only", "archive_sources_catalogued"}
               for row in plan["lessons"])
    assert all(row["provider_count"] == 0 for row in plan["lessons"])


def test_manifest_accepts_local_checksum_verified_historical_archive():
    result = validate_archive_manifest(valid_manifest())
    assert result["status"] == "available"
    assert result["historical_only"] is True
    assert result["sha256"] == "a" * 64
    windows_path = validate_archive_manifest(valid_manifest(local_path="C:/Genesis/archives/BTCUSDT.zip"))
    assert windows_path["status"] == "available"


def test_manifest_rejects_unknown_provider_or_unsupported_dataset():
    assert validate_archive_manifest(valid_manifest(provider_id="unknown"))["reason"] == "unknown_provider"
    assert validate_archive_manifest(valid_manifest(dataset_id="live_websocket"))["reason"] == "unsupported_provider_dataset"


def test_manifest_rejects_remote_or_unchecksummed_archive():
    assert validate_archive_manifest(valid_manifest(local_path="https://example.com/data.csv"))["reason"] == "local_archive_path_required"
    assert validate_archive_manifest(valid_manifest(sha256="not-a-hash"))["reason"] == "valid_sha256_required"


def test_manifest_rejects_live_data_and_future_or_inverted_timestamps():
    assert validate_archive_manifest(valid_manifest(data_mode="live"))["reason"] == "historical_archive_only"
    assert validate_archive_manifest(valid_manifest(available_at_ms=1706745600000))["reason"] == "manifest_chronology_invalid"
    assert validate_archive_manifest(valid_manifest(coverage_start_ms=1707000000000))["reason"] == "manifest_chronology_invalid"


def test_all_provider_entries_are_explicitly_archive_or_export_access():
    allowed = {
        "public_archive", "monthly_sample_public_full_history_plan_dependent",
        "archive_or_user_supplied", "api_export_plan_dependent", "community_export",
        "public_api_export_plan_dependent", "api_key_or_manual_csv_export",
        "user_supplied_archive", "historical_export_required",
    }
    assert all(provider["access"] in allowed for provider in PROVIDERS.values())
    assert all(provider["datasets"] for provider in PROVIDERS.values())



def test_fallback_resolver_uses_next_provider_when_primary_coverage_is_short():
    primary = valid_manifest(dataset_id="spot_agg_trades", coverage_start_ms=1705000000000)
    secondary = valid_manifest(
        provider_id="bybit_public_archive",
        dataset_id="spot_trades",
        local_path="archives/bybit/BTCUSDT-spot-trades.zip",
        source_id="bybit_public_archive:spot:BTCUSDT",
    )
    result = resolve_historical_archive_fallback(
        31, [primary, secondary],
        coverage_start_ms=1704067200000,
        coverage_end_ms=1706745600000,
        decision_time_ms=1706745603000,
    )
    assert result["status"] == "available"
    assert result["selected_provider_id"] == "bybit_public_archive"
    assert result["fallback_rank"] == 2
    assert result["provider_independence"] == "not_verified"
    assert result["merge_policy"] == "single_provider_archive_selected_no_cross_provider_merge"
    assert result["rejected_candidates"][0]["reason"] == "coverage_window_not_satisfied"


def test_fallback_resolver_distinguishes_archive_retrieval_from_record_availability():
    future = valid_manifest(available_at_ms=1706745609000)
    result = resolve_historical_archive_fallback(
        2, [future],
        coverage_start_ms=1704067200000,
        coverage_end_ms=1706745600000,
        decision_time_ms=1706745603000,
    )
    assert result["status"] == "available"
    assert result["archive_acquired_after_decision"] is True
    assert result["point_in_time_filter_required"] is True
    assert result["record_availability_model"] == "row_level_available_at_ms"


def test_fallback_resolver_respects_dataset_allowlist_and_internal_lessons():
    manifest = valid_manifest()
    rejected = resolve_historical_archive_fallback(
        2, [manifest],
        coverage_start_ms=1704067200000,
        coverage_end_ms=1706745600000,
        decision_time_ms=1706745603000,
        allowed_dataset_ids=["spot_agg_trades"],
    )
    assert rejected["status"] == "unavailable"
    assert rejected["rejected_candidates"][0]["reason"] == "dataset_not_allowed"
    internal = resolve_historical_archive_fallback(
        20, [], coverage_start_ms=1704067200000,
        coverage_end_ms=1706745600000, decision_time_ms=1706745603000,
    )
    assert internal["status"] == "internal_only"



def test_manifest_rejects_malformed_unhashable_provider_identity():
    assert validate_archive_manifest(valid_manifest(provider_id=["binance_vision"]))["reason"] == "unknown_provider"
    assert validate_archive_manifest(valid_manifest(dataset_id=["spot_klines"]))["reason"] == "unsupported_provider_dataset"
    assert validate_archive_manifest(valid_manifest(record_availability_model=""))["reason"] == "record_availability_model_required"



def test_bybit_public_archive_has_trade_lesson_routes_and_no_l2_claim():
    for lesson_id in (1, 31, 44, 49):
        domain, providers = LESSON_SOURCES[lesson_id]
        assert domain == "trades"
        assert "bybit_public_archive" in providers
    assert "inverse_trades" in PROVIDERS["bybit_public_archive"]["datasets"]
    assert "trades" in PROVIDERS["bybit_public_archive"]["domains"]
    assert "ohlcv" not in PROVIDERS["bybit_public_archive"]["domains"]
    assert "order_book_l2" not in PROVIDERS["bybit_public_archive"]["domains"]
    plan = build_historical_source_plan([2, 31])
    by_id = {row["lesson_id"]: row for row in plan["lessons"]}
    assert "bybit_public_archive" not in by_id[2]["provider_ids"]
    bybit = next(p for p in by_id[31]["providers"]
                 if p["provider_id"] == "bybit_public_archive")
    assert set(bybit["compatible_dataset_ids"]) == {
        "spot_trades", "linear_trades", "inverse_trades"
    }



def test_fallback_rejects_trade_archive_as_ohlcv_evidence():
    trade_archive = valid_manifest(
        provider_id="binance_vision",
        dataset_id="spot_agg_trades",
        local_path="archives/binance/BTCUSDT-spot-aggtrades.zip",
        source_id="binance_vision:spot:BTCUSDT:aggTrades",
    )
    result = resolve_historical_archive_fallback(
        2, [trade_archive],
        coverage_start_ms=1704067200000,
        coverage_end_ms=1706745600000,
        decision_time_ms=1706745603000,
    )
    assert result["status"] == "unavailable"
    assert result["rejected_candidates"][0]["reason"] == "dataset_not_compatible_with_lesson_domain"
