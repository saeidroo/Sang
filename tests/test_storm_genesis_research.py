from backend.learning.storm_genesis_research import (
    analyze_cross_venue_integrity,
    analyze_multi_timeframe_structure,
    analyze_onchain_network_activity,
    evaluate_walk_forward_outcomes,
    run_lessons_21_to_24,
)

NOW = 1_800_000_000_000


def _bars(interval_ms, count=24):
    closes = [
        10, 12, 10, 13, 11, 14, 12, 15, 13, 16, 14, 17,
        15, 18, 16, 19, 17, 20, 18, 21, 19, 22, 20, 23,
    ][:count]
    rows = []
    start = NOW - count * interval_ms - 1000
    for index, close in enumerate(closes):
        open_time = start + index * interval_ms
        rows.append({
            "open_time_ms": open_time,
            "close_time_ms": open_time + interval_ms,
            "available_at_ms": open_time + interval_ms,
            "open": close - 0.2, "high": close + 0.5,
            "low": close - 0.5, "close": close, "volume": 100.0,
        })
    return rows


def _frame(tf, interval):
    bars = _bars(interval)
    return {
        "timeframe_id": tf, "instrument_id": "BTC-USDT",
        "quote_currency": "USDT", "venue_id": "binance",
        "instrument_type": "spot", "availability_semantics": "provider_observed",
        "source_id": "venue-feed-"+tf,
        "interval_ms": interval, "observed_at_ms": NOW - 900,
        "available_at_ms": NOW - 800, "bars": bars,
    }


def _mtf_policy():
    return {
        "left_bars": 1, "right_bars": 1,
        "max_bar_age_ms": 10 * 86_400_000,
        "min_timeframes": 2,
        "candidate_side": "long",
    }


def test_lesson21_aligns_confirmed_multitimeframe_structure():
    out = analyze_multi_timeframe_structure(
        [_frame("1m", 60_000), _frame("5m", 300_000)],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    assert out["status"] == "available"
    assert out["alignment"] == "aligned_bullish"
    assert out["stance"] == "supports"
    assert out["lookahead_safe"] is True
    assert all(row["lookahead_safe"] for row in out["timeframes"])


def test_lesson21_rejects_timeframe_label_interval_mismatch():
    wrong = _frame("1h", 60_000)
    out = analyze_multi_timeframe_structure(
        [wrong, _frame("5m", 300_000)],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    assert out["status"] == "partial"
    assert out["stance"] == "unknown"
    assert out["timeframes"][0]["status"] == "invalid_data"
    assert out["timeframes"][0]["reason"] == "timeframe_id_interval_mismatch_or_unsupported"


def test_lesson21_rejects_aliases_of_the_same_interval_as_duplicate_timeframes():
    out = analyze_multi_timeframe_structure(
        [_frame("1h", 3_600_000), _frame("60m", 3_600_000)],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "timeframes_must_share_instrument_quote_venue_market_type_and_unique_intervals"


def test_lesson21_rejects_venue_or_instrument_type_mixing():
    other_venue = _frame("5m", 300_000)
    other_venue["venue_id"] = "bybit"
    out = analyze_multi_timeframe_structure(
        [_frame("1m", 60_000), other_venue],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == (
        "timeframes_must_share_instrument_quote_venue_market_type_and_unique_intervals"
    )

    other_market = _frame("5m", 300_000)
    other_market["instrument_type"] = "linear_perpetual"
    out = analyze_multi_timeframe_structure(
        [_frame("1m", 60_000), other_market],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    assert out["status"] == "invalid_data"


def test_lesson21_requires_explicit_market_and_availability_identity():
    missing = _frame("1m", 60_000)
    missing.pop("venue_id")
    out = analyze_multi_timeframe_structure(
        [missing, _frame("5m", 300_000)],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    assert out["status"] == "partial"
    assert out["timeframes"][0]["status"] == "insufficient_data"
    assert out["timeframes"][0]["reason"] == (
        "timeframe_market_identity_provenance_and_sufficient_bars_required"
    )

    unknown_semantics = _frame("1m", 60_000)
    unknown_semantics["availability_semantics"] = "guessed"
    out = analyze_multi_timeframe_structure(
        [unknown_semantics, _frame("5m", 300_000)],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    assert out["timeframes"][0]["status"] == "invalid_data"
    assert out["timeframes"][0]["reason"] == "availability_semantics_must_be_explicit"


def test_lesson21_exposes_when_each_swing_pivot_was_confirmed():
    out = analyze_multi_timeframe_structure(
        [_frame("1m", 60_000), _frame("5m", 300_000)],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    for frame in out["timeframes"]:
        for key in ("confirmed_swing_high", "confirmed_swing_low"):
            pivot = frame[key]
            assert pivot["confirmed_at_ms"] >= pivot["time_ms"]
            assert pivot["confirmed_at_ms"] <= frame["latest_close_time_ms"]


def test_lesson21_rejects_unknown_candidate_side_policy():
    policy = _mtf_policy()
    policy["candidate_side"] = "sideways"
    out = analyze_multi_timeframe_structure(
        [_frame("1m", 60_000), _frame("5m", 300_000)],
        observed_at_ms=NOW, policy=policy,
    )
    assert out["status"] == "invalid_request"
    assert out["reason"] == "candidate_side_must_be_long_or_short_when_supplied"


def test_lesson21_does_not_cast_bullish_bias_as_support_without_candidate_side():
    policy = _mtf_policy()
    policy.pop("candidate_side")
    out = analyze_multi_timeframe_structure(
        [_frame("1m", 60_000), _frame("5m", 300_000)],
        observed_at_ms=NOW, policy=policy,
    )
    assert out["market_bias"] == "bullish"
    assert out["stance"] == "unknown"
    assert out["candidate_side"] is None


def test_lesson21_maps_bias_to_short_candidate_correctly():
    def bearish_frame(tf, interval):
        frame = _frame(tf, interval)
        for bar in frame["bars"]:
            old_high, old_low = bar["high"], bar["low"]
            bar["open"] = 50 - bar["open"]
            bar["close"] = 50 - bar["close"]
            bar["high"] = 50 - old_low
            bar["low"] = 50 - old_high
        frame["bars"].sort(key=lambda row: row["open_time_ms"])
        return frame

    policy = _mtf_policy()
    policy["candidate_side"] = "short"
    out = analyze_multi_timeframe_structure(
        [bearish_frame("1m", 60_000), bearish_frame("5m", 300_000)],
        observed_at_ms=NOW, policy=policy,
    )
    assert out["market_bias"] == "bearish"
    assert out["stance"] == "supports"
    assert out["candidate_side"] == "short"


def test_lesson21_rejects_timeframe_gap_instead_of_filling_it():
    frame1 = _frame("1m", 60_000)
    frame2 = _frame("5m", 300_000)
    frame1["bars"][8]["open_time_ms"] += 1
    out = analyze_multi_timeframe_structure(
        [frame1, frame2], observed_at_ms=NOW, policy=_mtf_policy()
    )
    assert out["status"] == "partial"
    assert out["stance"] == "unknown"


def test_lesson21_rejects_future_or_unclosed_candle():
    frame = _frame("1m", 60_000)
    frame["bars"][-1]["available_at_ms"] = NOW + 1
    out = analyze_multi_timeframe_structure(
        [frame, _frame("5m", 300_000)],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    assert out["status"] == "partial"


def _venue_policy():
    return {
        "min_venues": 2, "max_age_ms": 60_000,
        "max_snapshot_skew_ms": 2_000,
        "max_mid_dispersion_bps": 100.0,
        "max_spread_bps": 100.0,
        "max_mark_index_deviation_bps": 50.0,
    }


def _venues():
    return [
        {
            "venue_id": "A", "instrument_id": "BTC-USDT",
            "quote_currency": "USDT", "instrument_type": "linear_perpetual",
            "settlement_currency": "USDT", "source_id": "feed-a",
            "timestamp_ms": NOW - 500, "available_at_ms": NOW - 400,
            "bid": 99.9, "ask": 100.1,
            "mark_price": 100.0, "index_price": 100.0,
        },
        {
            "venue_id": "B", "instrument_id": "BTC-USDT",
            "quote_currency": "USDT", "instrument_type": "linear_perpetual",
            "settlement_currency": "USDT", "source_id": "feed-b",
            "timestamp_ms": NOW - 400, "available_at_ms": NOW - 300,
            "bid": 100.0, "ask": 100.2,
            "mark_price": 100.1, "index_price": 100.0,
        },
    ]


def test_lesson22_accepts_cross_venue_quotes_within_explicit_policy():
    out = analyze_cross_venue_integrity(
        _venues(), observed_at_ms=NOW, policy=_venue_policy()
    )
    assert out["status"] == "available"
    assert out["stance"] == "supports"
    assert out["integrity_state"] == "cross_venue_quotes_within_configured_limits"
    assert out["venue_count"] == 2


def test_lesson22_marks_large_cross_venue_dislocation_as_contradictory_evidence():
    rows = _venues()
    rows[1]["bid"] = 104.0
    rows[1]["ask"] = 104.2
    rows[1]["mark_price"] = 104.1
    rows[1]["index_price"] = 100.0
    out = analyze_cross_venue_integrity(
        rows, observed_at_ms=NOW, policy=_venue_policy()
    )
    assert out["status"] == "available"
    assert out["stance"] == "contradicts"
    assert out["integrity_state"] == "venue_dislocation_or_quote_integrity_stress"


def test_lesson22_rejects_non_finite_mark_index_deviation():
    rows = _venues()
    rows[0]["mark_price"] = 1e308
    rows[0]["index_price"] = 1e-308
    out = analyze_cross_venue_integrity(
        rows, observed_at_ms=NOW, policy=_venue_policy()
    )
    assert out["status"] == "partial"
    assert out["valid_venue_count"] == 1
    assert out["rejected"]["malformed"] == 1
    assert out["source_ids"] == ["feed-b"]
    assert out.get("stance") != "supports"


def test_lesson22_deduplicates_venue_ids_case_insensitively():
    rows = _venues()
    rows[1]["venue_id"] = "a"
    out = analyze_cross_venue_integrity(
        rows, observed_at_ms=NOW, policy=_venue_policy()
    )
    assert out["status"] == "partial"
    assert out["valid_venue_count"] == 1
    assert out["rejected"]["duplicate_venue"] == 1


def test_lesson22_allows_spot_quotes_without_nonexistent_mark_or_index_prices():
    rows = _venues()
    for row in rows:
        row["instrument_type"] = "spot"
        row.pop("settlement_currency", None)
        row.pop("mark_price", None)
        row.pop("index_price", None)
    out = analyze_cross_venue_integrity(
        rows, observed_at_ms=NOW, policy=_venue_policy()
    )
    assert out["status"] == "available"
    assert out["instrument_type"] == "spot"
    assert out["mark_index_required"] is False
    assert out["mark_index_coverage"] == 0
    assert out["stance"] == "supports"


def test_lesson22_never_mixes_spot_and_perpetual_in_one_comparison():
    rows = _venues()
    rows[1]["instrument_type"] = "spot"
    rows[1].pop("settlement_currency", None)
    rows[1].pop("mark_price", None)
    rows[1].pop("index_price", None)
    out = analyze_cross_venue_integrity(
        rows, observed_at_ms=NOW, policy=_venue_policy()
    )
    assert out["status"] == "partial"
    assert out["venue_count"] == 1
    assert out["rejected"]["identity_mismatch"] == 1
    assert out.get("stance") != "supports"


def test_lesson22_derivatives_require_mark_and_index_at_every_venue():
    rows = _venues()
    rows[1].pop("mark_price", None)
    rows[1].pop("index_price", None)
    out = analyze_cross_venue_integrity(
        rows, observed_at_ms=NOW, policy=_venue_policy()
    )
    assert out["status"] == "partial"
    assert out["venue_count"] == 1
    assert out["rejected"]["malformed"] == 1


def test_lesson22_requires_same_instrument_and_quote_currency():
    rows = _venues()
    rows[1]["quote_currency"] = "EUR"
    out = analyze_cross_venue_integrity(
        rows, observed_at_ms=NOW, policy=_venue_policy()
    )
    assert out["status"] == "partial"
    assert out["venue_count"] == 1
    assert out["required_venue_count"] == 2


def _onchain_observations():
    rows = []
    metrics = {
        "active_addresses": [100, 110, 130, 140],
        "transaction_count": [200, 210, 260, 270],
    }
    for metric, values in metrics.items():
        for index, value in enumerate(values):
            start = NOW - 800 + index * 100
            end = start + 100
            rows.append({
                "observation_id": f"{metric}-{index}",
                "metric": metric, "asset_id": "COIN",
                "chain_id": "chain-x", "source_id": "chain-indexer",
                "unit": "count", "period_start_ms": start,
                "period_end_ms": end, "available_at_ms": end + 1,
                "value": value,
            })
    return rows


def _onchain_policy():
    return {
        "required_metrics": ["active_addresses", "transaction_count"],
        "baseline_period_count": 2, "current_period_count": 2,
        "max_age_ms": 2_000, "min_samples_per_window": 2,
        "positive_change_pct": 10.0, "negative_change_pct": 10.0,
    }



def test_lesson23_normalizes_required_metric_names_before_validation():
    policy = _onchain_policy()
    policy["required_metrics"] = [" active_addresses ", "transaction_count"]
    out = analyze_onchain_network_activity(
        _onchain_observations(), observed_at_ms=NOW, policy=policy
    )
    assert out["status"] == "available"
    assert out["required_metrics"] == ["active_addresses", "transaction_count"]


def test_lesson23_rejects_duplicate_metric_names_after_normalization():
    policy = _onchain_policy()
    policy["required_metrics"] = ["active_addresses", " active_addresses "]
    out = analyze_onchain_network_activity(
        _onchain_observations(), observed_at_ms=NOW, policy=policy
    )
    assert out["status"] == "invalid_request"
    assert out["score"] is None
    assert out["stance"] == "unknown"

def test_lesson23_detects_broad_network_activity_expansion():
    out = analyze_onchain_network_activity(
        _onchain_observations(), observed_at_ms=NOW, policy=_onchain_policy()
    )
    assert out["status"] == "available"
    assert out["activity_state"] == "broad_activity_expansion"
    assert out["stance"] == "supports"
    assert len(out["metric_summaries"]) == 2


def test_lesson23_rejects_extra_malformed_observation_even_when_windows_are_complete():
    rows = _onchain_observations()
    rows.append({
        "observation_id": "bad-extra", "metric": "active_addresses",
        "asset_id": "COIN", "chain_id": "chain-a", "source_id": "indexer-a",
        "unit": "count", "period_start_ms": NOW - 500,
        "period_end_ms": NOW - 400, "available_at_ms": NOW - 300,
        "value": float("nan"),
    })
    out = analyze_onchain_network_activity(
        rows, observed_at_ms=NOW, policy=_onchain_policy()
    )
    assert out["status"] == "partial"
    assert out["stance"] == "unknown"
    assert out["rejected"]["malformed"] == 1


def test_lesson23_scopes_observation_ids_by_metric_and_source():
    rows = _onchain_observations()
    active_id = next(row["observation_id"] for row in rows
                     if row["metric"] == "active_addresses")
    transaction_row = next(row for row in rows
                           if row["metric"] == "transaction_count")
    transaction_row["observation_id"] = active_id
    out = analyze_onchain_network_activity(
        rows, observed_at_ms=NOW, policy=_onchain_policy()
    )
    assert out["status"] == "available"
    assert out["rejected"]["duplicate_period"] == 0
    assert len(out["metric_summaries"]["active_addresses"]["observation_ids"]) == 4
    assert len(out["metric_summaries"]["transaction_count"]["observation_ids"]) == 4


def test_lesson23_rejects_source_switch_inside_one_metric_series():
    rows = _onchain_observations()
    transaction_rows = [row for row in rows if row["metric"] == "transaction_count"]
    transaction_rows[-1]["source_id"] = "indexer-b"
    out = analyze_onchain_network_activity(
        rows, observed_at_ms=NOW, policy=_onchain_policy()
    )
    assert out["status"] == "partial"
    assert out["stance"] == "unknown"
    assert out["rejected"]["source_mismatch"] == 1


def test_lesson23_requires_identical_period_windows_across_required_metrics():
    rows = _onchain_observations()
    for row in rows:
        if row["metric"] == "transaction_count":
            row["period_start_ms"] -= 1_000
            row["period_end_ms"] -= 1_000
            row["available_at_ms"] -= 1_000
    out = analyze_onchain_network_activity(
        rows, observed_at_ms=NOW, policy=_onchain_policy()
    )
    assert out["status"] == "partial"
    assert out["stance"] == "unknown"
    assert out["rejected"]["metric_window_mismatch"] == 1
    assert out["metric_period_alignment_valid"] is False


def test_lesson23_excludes_unrequested_metric_from_evidence_provenance():
    rows = _onchain_observations()
    extra = dict(rows[-1])
    extra.update({
        "observation_id": "unrequested-extra",
        "metric": "unrequested_metric",
        "source_id": "unrequested-provider",
        "period_start_ms": NOW - 500,
        "period_end_ms": NOW - 400,
        "available_at_ms": NOW + 500,
        "value": float("nan"),
    })
    rows.append(extra)
    out = analyze_onchain_network_activity(
        rows, observed_at_ms=NOW, policy=_onchain_policy()
    )
    assert out["status"] == "available"
    assert out["source_ids"] == ["chain-indexer"]
    assert out["rejected"]["malformed"] == 0
    assert out["rejected"]["future_or_unavailable"] == 0
    assert all("unrequested" not in item for item in out["evidence_ids"])


def test_lesson23_requires_contiguous_point_in_time_network_periods():
    rows = _onchain_observations()
    rows[0]["available_at_ms"] = NOW + 1
    out = analyze_onchain_network_activity(
        rows, observed_at_ms=NOW, policy=_onchain_policy()
    )
    assert out["status"] == "partial"
    assert out["stance"] == "unknown"


def _outcome_samples(count=12):
    rows = []
    for index in range(count):
        decision = NOW - (count - index) * 10_000
        entry = 100.0
        exit_price = 101.0 if index % 2 == 0 else 99.0
        rows.append({
            "sample_id": f"sample-{index}",
            "candidate_id": f"candidate-{index}",
            "candidate_side": "long",
            "instrument_id": "COIN-USDT",
            "source_id": "historical-outcome-provider",
            "decision_time_ms": decision,
            "decision_available_at_ms": decision - 1,
            "entry_time_ms": decision,
            "exit_time_ms": decision + 5_000,
            "outcome_available_at_ms": decision + 5_001,
            "entry_price": entry, "exit_price": exit_price,
            "contract_model": "linear", "cost_scope": "all_in_bps",
            "total_cost_bps": 10.0,
        })
    return rows


def _outcome_policy():
    return {
        "train_fraction": 0.6, "min_train_samples": 4,
        "min_oos_samples": 3, "embargo_ms": 0,
        "positive_label_threshold_bps": 10.0,
        "negative_label_threshold_bps": 10.0,
        "min_oos_positive": 1, "min_oos_negative": 1,
        "min_oos_instruments": 1,
    }


def _dataset_metadata():
    return {
        "dataset_version": "historical-set-v1",
        "universe_snapshot_id": "universe-2026-01",
        "label_policy_version": "net-return-label-v1",
        "survivorship_controlled": True,
        "available_at_ms": NOW - 1,
    }


def test_lesson24_builds_hindsight_labels_and_purges_chronological_train_overlap():
    out = evaluate_walk_forward_outcomes(
        _outcome_samples(), observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert out["status"] == "available"
    assert out["validation_gate"] == "pass"
    assert out["chronological_split"]["train_count_after_purge"] >= 4
    assert out["chronological_split"]["train_purge_uses_outcome_available_time"] is True
    assert out["chronological_split"]["oos_count"] >= 3
    assert out["oos_metrics"]["directional_hit_rate"] == 0.4
    assert out["calibration_activated"] is False
    assert out["score"] is None


def test_lesson24_computes_short_outcome_with_short_direction():
    rows = _outcome_samples()
    rows[0]["candidate_side"] = "short"
    rows[0]["exit_price"] = 99.0
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    sample = next(row for row in out["samples"] if row["sample_id"] == "sample-0")
    assert sample["gross_return_bps"] == 100.0
    assert sample["net_return_bps"] == 90.0
    assert sample["label"] == "positive"


def test_lesson24_abstains_when_candidate_side_is_missing_or_invalid():
    rows = _outcome_samples()
    rows[0].pop("candidate_side")
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert out["status"] == "partial"
    assert out["rejected"]["malformed"] == 1


def test_lesson24_blocks_survivorship_unverified_or_insufficient_data():
    metadata = {**_dataset_metadata(), "survivorship_controlled": False}
    out = evaluate_walk_forward_outcomes(
        _outcome_samples(3), observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=metadata,
    )
    assert out["status"] == "partial"
    assert out["validation_gate"] == "blocked"
    assert "SURVIVORSHIP_CONTROL_NOT_VERIFIED" in out["reason_codes"]


def test_lesson24_requires_explicit_oos_instrument_coverage():
    rows = _outcome_samples()
    policy = _outcome_policy()
    policy["min_oos_instruments"] = 2
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=policy, dataset_metadata=_dataset_metadata(),
    )
    assert out["validation_gate"] == "blocked"
    assert out["validation_ready"] is False
    assert out["chronological_split"]["oos_instrument_count"] == 1
    assert out["chronological_split"]["required_oos_instrument_count"] == 2
    assert "OOS_INSTRUMENT_COVERAGE_INSUFFICIENT" in out["reason_codes"]


def test_lesson24_rejects_duplicate_conflict_and_future_outcomes():
    rows = _outcome_samples()
    rows.append({**rows[0], "exit_price": 105.0})
    rows.append({**rows[1], "sample_id": "future", "outcome_available_at_ms": NOW + 1})
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert out["rejected"]["conflicting_duplicate"] == 1
    assert out["rejected"]["future_or_unavailable"] == 1
    assert out["status"] == "partial"


def test_extended_research_runner_exposes_lessons_21_to_24_without_scoring():
    out = run_lessons_21_to_24({}, observed_at_ms=NOW)
    assert set(out["lessons"]) == {"21", "22", "23", "24"}
    assert out["mode"] == "SHADOW_ONLY"
    assert out["real_orders_enabled"] is False
    assert all(row["score"] is None for row in out["lessons"].values())


def test_full_pipeline_wires_lessons_21_to_24_into_lesson25_coordinator():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "candidate_id": "candidate-25",
        "foundation_payload": {},
        "context_payload": {},
        "advanced_payload": {},
        "extended_payload": {},
        "research_payload": {
            "lesson_21_payload": {
                "timeframes": [_frame("1m", 60_000), _frame("5m", 300_000)],
                "policy": _mtf_policy(),
            },
            "lesson_22_payload": {
                "snapshots": _venues(), "policy": _venue_policy(),
            },
            "lesson_23_payload": {
                "observations": _onchain_observations(),
                "policy": _onchain_policy(),
            },
            "lesson_24_payload": {
                "samples": _outcome_samples(),
                "policy": _outcome_policy(),
                "dataset_metadata": _dataset_metadata(),
            },
        },
    })
    statuses = out["consensus"]["lesson_statuses"]
    assert statuses["20"]["status"] == "available"
    assert statuses["21"]["status"] == "available"
    assert statuses["22"]["status"] == "available"
    assert statuses["23"]["status"] == "available"
    assert statuses["24"]["status"] == "available"
    assert out["lesson_20_coordination_checkpoint"]["independent_vote"] is False
    assert out["lesson_25_final_coordination"] == out["consensus"]
    assert out["consensus"]["coverage"]["required_lessons"] == 28
    assert out["consensus"]["walk_forward_validation_gate"]["lesson_24_passed"] is True
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["mode"] == "SHADOW_ONLY"
    assert out["real_orders_enabled"] is False


def test_lesson24_purges_training_outcomes_not_available_before_oos_cutoff():
    rows = _outcome_samples()
    # Index 6 is in the nominal train partition; its label only becomes
    # available after the first OOS decision, so it must be purged.
    rows[6]["outcome_available_at_ms"] = rows[7]["decision_time_ms"] + 1
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert out["status"] == "available"
    assert out["chronological_split"]["purged_train_count"] >= 1
    assert out["chronological_split"]["train_count_after_purge"] < out["chronological_split"]["raw_train_count"]


def test_lesson24_rejects_unsupported_contracts_and_incomplete_cost_scope():
    rows = _outcome_samples()
    rows[0]["contract_model"] = "inverse"
    rows[1]["cost_scope"] = "price_only"
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert out["status"] == "partial"
    assert out["rejected"]["malformed"] == 2
    assert all(row["sample_id"] not in {"sample-0", "sample-1"} for row in out["samples"])


def test_lesson24_rejects_spot_short_without_supported_margin_contract():
    rows = _outcome_samples()
    rows[0]["contract_model"] = "spot"
    rows[0]["candidate_side"] = "short"
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert out["status"] == "partial"
    assert out["rejected"]["malformed"] == 1
    assert all(row["sample_id"] != "sample-0" for row in out["samples"])


def test_lesson24_keeps_all_rows_at_same_decision_timestamp_in_one_partition():
    rows = _outcome_samples(12)
    paired = []
    for row in rows:
        paired.append(row)
        paired.append({
            **row,
            "sample_id": "paired-" + row["sample_id"],
            "candidate_id": "paired-" + row["candidate_id"],
            "instrument_id": "OTHER-USDT",
            "candidate_side": "short",
            "exit_price": 99.0 if row["exit_price"] > row["entry_price"] else 101.0,
        })
    out = evaluate_walk_forward_outcomes(
        paired, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    split = out["chronological_split"]
    assert split["split_unit"] == "unique_decision_timestamp"
    assert split["same_decision_timestamp_never_split"] is True
    raw_train = set(split["raw_train_sample_ids"])
    oos = set(split["oos_sample_ids"])
    assert raw_train.isdisjoint(oos)
    assert raw_train | oos == {row["sample_id"] for row in paired}
    for timestamp in {row["decision_time_ms"] for row in paired}:
        group = {row["sample_id"] for row in paired if row["decision_time_ms"] == timestamp}
        assert group <= raw_train or group <= oos


def test_lesson24_recomputes_source_provenance_after_conflicting_duplicate_is_removed():
    rows = _outcome_samples()
    rows.append({**rows[0], "source_id": "conflicting-provider", "exit_price": 105.0})
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert out["rejected"]["conflicting_duplicate"] == 1
    assert out["source_id"] == "historical-outcome-provider"
    assert out["source_ids"] == ["historical-outcome-provider"]
    assert "conflicting-provider" not in out["source_ids"]


def test_lesson24_labels_oos_ratio_as_outcome_share_not_model_accuracy():
    out = evaluate_walk_forward_outcomes(
        _outcome_samples(), observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    metrics = out["oos_metrics"]
    assert metrics["metric_semantics"] == (
        "positive_outcome_share_among_non_neutral_candidate_side_oos_rows"
    )
    assert metrics["not_model_prediction_accuracy"] is True


def test_lesson24_failed_validation_gate_blocks_full_genesis_readiness():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    metadata = _dataset_metadata()
    metadata["survivorship_controlled"] = False
    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "candidate_id": "candidate-24-blocked",
        "foundation_payload": {},
        "context_payload": {},
        "advanced_payload": {},
        "extended_payload": {},
        "research_payload": {
            "lesson_21_payload": {
                "timeframes": [_frame("1m", 60_000), _frame("5m", 300_000)],
                "policy": _mtf_policy(),
            },
            "lesson_22_payload": {
                "snapshots": _venues(), "policy": _venue_policy(),
            },
            "lesson_23_payload": {
                "observations": _onchain_observations(),
                "policy": _onchain_policy(),
            },
            "lesson_24_payload": {
                "samples": _outcome_samples(),
                "policy": _outcome_policy(),
                "dataset_metadata": metadata,
            },
        },
    })
    gate = out["consensus"]["walk_forward_validation_gate"]
    assert gate["lesson_24_passed"] is False
    assert gate["validation_gate"] == "blocked"
    assert "WALK_FORWARD_OUTCOME_VALIDATION_NOT_PASSED" in out["consensus"]["reason_codes"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_lesson21_neutral_timeframe_does_not_count_as_full_bullish_alignment():
    neutral = _frame("15m", 900_000)
    for index, bar in enumerate(neutral["bars"]):
        close = 10.0 if index % 2 == 0 else 12.0
        bar["open"] = close
        bar["high"] = close + 0.5
        bar["low"] = close - 0.5
        bar["close"] = close
    out = analyze_multi_timeframe_structure(
        [_frame("1m", 60_000), neutral],
        observed_at_ms=NOW, policy=_mtf_policy(),
    )
    assert out["status"] == "available"
    assert out["alignment"] == "incomplete_timeframe_alignment"
    assert out["stance"] == "unknown"


def test_lesson23_invalidates_duplicate_observation_id_instead_of_counting_twice():
    rows = _onchain_observations()
    rows.append({**rows[0], "value": 999})
    out = analyze_onchain_network_activity(
        rows, observed_at_ms=NOW, policy=_onchain_policy()
    )
    assert out["status"] == "partial"
    assert out["rejected"]["duplicate_period"] == 1
    assert "onchain:active_addresses-0" not in out["evidence_ids"]


def test_lesson24_blocks_oos_validation_when_one_directional_class_is_absent():
    rows = _outcome_samples()
    for row in rows[7:]:
        row["exit_price"] = 101.0
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert out["status"] == "partial"
    assert out["validation_gate"] == "blocked"
    assert "OOS_POSITIVE_AND_NEGATIVE_CLASS_COVERAGE_INSUFFICIENT" in out["reason_codes"]


def test_lesson24_reports_sample_ids_purged_by_late_outcome_availability():
    rows = _outcome_samples()
    rows[6]["outcome_available_at_ms"] = rows[7]["decision_time_ms"] + 1
    out = evaluate_walk_forward_outcomes(
        rows, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert "sample-6" in out["chronological_split"]["purged_sample_ids"]
    assert "sample-6" not in out["chronological_split"]["train_sample_ids_after_purge"]
