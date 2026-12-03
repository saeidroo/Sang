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
        "quote_currency": "USDT", "source_id": "venue-feed-"+tf,
        "interval_ms": interval, "observed_at_ms": NOW - 900,
        "available_at_ms": NOW - 800, "bars": bars,
    }


def _mtf_policy():
    return {
        "left_bars": 1, "right_bars": 1,
        "max_bar_age_ms": 10 * 86_400_000,
        "min_timeframes": 2,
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
            "quote_currency": "USDT", "source_id": "feed-a",
            "timestamp_ms": NOW - 500, "available_at_ms": NOW - 400,
            "bid": 99.9, "ask": 100.1,
            "mark_price": 100.0, "index_price": 100.0,
        },
        {
            "venue_id": "B", "instrument_id": "BTC-USDT",
            "quote_currency": "USDT", "source_id": "feed-b",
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


def test_lesson23_detects_broad_network_activity_expansion():
    out = analyze_onchain_network_activity(
        _onchain_observations(), observed_at_ms=NOW, policy=_onchain_policy()
    )
    assert out["status"] == "available"
    assert out["activity_state"] == "broad_activity_expansion"
    assert out["stance"] == "supports"
    assert len(out["metric_summaries"]) == 2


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
            "instrument_id": "COIN-USDT",
            "source_id": "historical-outcome-provider",
            "decision_time_ms": decision,
            "decision_available_at_ms": decision - 1,
            "entry_time_ms": decision,
            "exit_time_ms": decision + 5_000,
            "outcome_available_at_ms": decision + 5_001,
            "entry_price": entry, "exit_price": exit_price,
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
    }


def _dataset_metadata():
    return {
        "dataset_version": "historical-set-v1",
        "universe_snapshot_id": "universe-2026-01",
        "label_policy_version": "net-return-label-v1",
        # Legacy caller boolean is retained for compatibility but is not proof.
        "survivorship_controlled": True,
        "available_at_ms": NOW - 1,
        "universe_manifest": {
            "universe_id": "universe-2026-01",
            "source_id": "historical-universe-provider",
            "evidence_id": "universe-snapshot-evidence-2026-01",
            "membership_rule": "all_listed_instruments_at_snapshot",
            "attestation_type": "source_completeness_manifest",
            "snapshot_time_ms": NOW - 200_000,
            "available_at_ms": NOW - 199_000,
            "member_instrument_ids": ["COIN-USDT"],
            "member_count": 1,
            "completeness_attested": True,
        },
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


def test_lesson24_blocks_survivorship_unverified_or_insufficient_data():
    metadata = {**_dataset_metadata(), "survivorship_controlled": False}
    metadata.pop("universe_manifest")
    out = evaluate_walk_forward_outcomes(
        _outcome_samples(3), observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=metadata,
    )
    assert out["status"] == "partial"
    assert out["validation_gate"] == "blocked"
    assert "SURVIVORSHIP_CONTROL_NOT_VERIFIED" in out["reason_codes"]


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


def test_lesson24_missing_outcome_dataset_is_partial_not_invalid_request():
    out = run_lessons_21_to_24({}, observed_at_ms=NOW)
    lesson24 = out["lessons"]["24"]
    assert lesson24["status"] == "partial"
    assert lesson24["reason"] == "historical_outcome_samples_not_supplied"
    assert lesson24["validation_gate"] == "blocked"
    assert lesson24["validation_ready"] is False
    assert lesson24["calibration_activated"] is False
    assert lesson24["score"] is None


def test_lesson24_ignores_legacy_survivorship_boolean_without_attested_universe_manifest():
    metadata = _dataset_metadata()
    metadata.pop("universe_manifest")
    metadata["survivorship_controlled"] = True

    out = evaluate_walk_forward_outcomes(
        _outcome_samples(), observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=metadata,
    )
    assert out["status"] == "partial"
    assert out["validation_gate"] == "blocked"
    assert out["validation_ready"] is False
    assert "SURVIVORSHIP_CONTROL_ATTESTATION_REQUIRED" in out["reason_codes"]


def test_lesson24_rejects_samples_outside_attested_historical_universe():
    samples = _outcome_samples()
    samples[0]["instrument_id"] = "ETH-USDT"
    out = evaluate_walk_forward_outcomes(
        samples, observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=_dataset_metadata(),
    )
    assert out["status"] == "partial"
    assert out["validation_gate"] == "blocked"
    assert out["validation_ready"] is False
    assert "SAMPLE_OUTSIDE_ATTESTED_HISTORICAL_UNIVERSE" in out["reason_codes"]


def test_lesson24_blocks_universe_manifest_that_postdates_sample_decisions():
    metadata = _dataset_metadata()
    metadata["universe_manifest"]["snapshot_time_ms"] = NOW - 1_000
    metadata["universe_manifest"]["available_at_ms"] = NOW - 900
    out = evaluate_walk_forward_outcomes(
        _outcome_samples(), observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=metadata,
    )
    assert out["status"] == "partial"
    assert out["validation_gate"] == "blocked"
    assert "HISTORICAL_UNIVERSE_MANIFEST_NOT_AVAILABLE_AT_DECISION" in out["reason_codes"]


def test_lesson24_blocks_manifest_first_available_after_sample_decision():
    metadata = _dataset_metadata()
    metadata["universe_manifest"]["available_at_ms"] = NOW - 1_000
    out = evaluate_walk_forward_outcomes(
        _outcome_samples(), observed_at_ms=NOW,
        policy=_outcome_policy(), dataset_metadata=metadata,
    )
    assert out["status"] == "partial"
    assert out["validation_gate"] == "blocked"
    assert "HISTORICAL_UNIVERSE_MANIFEST_NOT_AVAILABLE_AT_DECISION" in out["reason_codes"]
