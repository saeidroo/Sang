from backend.learning.storm_genesis_lessons_31_35 import (
    analyze_auction_value, analyze_downside_tail_risk,
    analyze_stablecoin_peg_integrity, analyze_venue_operational_health,
    coordinate_lessons_1_to_34, run_lessons_31_to_35,
)

NOW = 1_800_000_000_000


def test_lesson31_volume_weighted_auction_value_is_closed_bar_and_side_aware():
    bars = [
        {"open_time_ms": NOW-3_000+i*1_000, "close_time_ms": NOW-2_000+i*1_000,
         "available_at_ms": NOW-2_000+i*1_000, "open": 100+i, "high": 102+i,
         "low": 99+i, "close": 101+i, "volume": 10,
         "evidence_id": f"auction-{i}"} for i in range(3)
    ]
    policy = {"source_id":"bars-feed", "instrument_id":"BTC-USDT",
              "interval_ms":1_000, "available_at_ms":NOW,
              "max_age_ms":5_000, "min_bars":3,
              "candidate_side":"long", "min_vwap_deviation_pct":0.1}
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["session_vwap"] is not None
    assert out["no_forecast"] is True
    bad = [dict(x) for x in bars]
    bad[-1]["close_time_ms"] = NOW+1
    assert analyze_auction_value(bad, observed_at_ms=NOW, policy=policy)["status"] == "invalid_data"


def test_lesson32_downside_expected_shortfall_is_historical_and_fail_closed():
    rows = [{"close_time_ms":NOW-8_000+i*1_000, "available_at_ms":NOW-8_000+i*1_000,
             "return_pct":v, "evidence_id":f"ret-{i}"}
            for i,v in enumerate([1, -1, 0.5, -2, 1.5, -8, -3, 2])]
    policy = {"source_id":"returns", "instrument_id":"ETH-USDT",
              "available_at_ms":NOW-1_000, "max_age_ms":10_000,
              "min_samples":6, "confidence_level":0.75,
              "max_expected_shortfall_pct":2}
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["historical_expected_shortfall_pct"] < -2
    assert out["risk_limit_exceeded"] is True
    assert out["risk_context_only"] is True
    assert out["directional_vote"] is False
    assert out["stance"] == "neutral"
    assert out["forecast_generated"] is False
    assert out["quantile_method"] == "empirical_nearest_rank_left_tail"
    assert out["tail_fraction"] == 0.25
    assert out["evidence_identity_mode"] == "explicit"
    assert out["derived_evidence_id_count"] == 0
    rows[-1]["close_time_ms"] = rows[-2]["close_time_ms"]
    assert analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)["status"] == "invalid_data"


def test_lesson33_requires_multiple_independent_venues_and_detects_peg_stress():
    rows = [
        {"source_id":f"src-{i}", "venue_id":f"venue-{i}", "asset_id":"USDC",
         "quote_currency":"USD", "snapshot_time_ms":NOW-100,
         "available_at_ms":NOW-50, "price":price, "evidence_id":f"peg-{i}"}
        for i,price in enumerate([0.997, 0.998, 0.996])
    ]
    policy = {"asset_id":"USDC", "peg_currency":"USD", "target_price":1.0,
              "max_deviation_bps":10, "max_dispersion_bps":20,
              "available_at_ms":NOW-50, "max_age_ms":1_000,
              "min_sources":2, "min_venues":2}
    out = analyze_stablecoin_peg_integrity(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["peg_state"] == "depeg_or_dispersion_stress"
    # Depeg stress is a risk context, never a market-direction vote.
    assert out["stance"] == "neutral"
    assert out["risk_context_only"] is True
    assert out["directional_vote"] is False
    assert out["independence_cryptographically_verified"] is False


def test_lesson34_operational_health_is_separate_from_quote_price_checks():
    rows = [
        {"venue_id":"v1", "source_id":"health-1", "last_heartbeat_ms":NOW-100,
         "available_at_ms":NOW-50, "sequence_gap_count":0,
         "rejected_message_count":0, "evidence_id":"health-v1"},
        {"venue_id":"v2", "source_id":"health-2", "last_heartbeat_ms":NOW-5_000,
         "available_at_ms":NOW-50, "sequence_gap_count":4,
         "rejected_message_count":3, "evidence_id":"health-v2"},
    ]
    policy = {"available_at_ms":NOW-50, "max_age_ms":10_000, "min_venues":2,
              "max_heartbeat_age_ms":1_000, "max_sequence_gaps":1,
              "max_rejected_messages":1}
    out = analyze_venue_operational_health(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["degraded_venues"] == ["v2"]
    # Venue degradation is a data-quality/risk context, not bearish market evidence.
    assert out["stance"] == "neutral"
    assert out["risk_context_only"] is True
    assert out["directional_vote"] is False
    assert out["operational_state"] == "degraded"


def _all_34():
    data = {}
    for lesson in range(1, 35):
        status = "available"
        result = {"lesson":lesson, "status":status, "stance":"neutral",
                  "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
                  "evidence_ids":[f"evidence-{lesson}"], "event_ids":[]}
        if lesson == 25:
            result["role"] = "coordinator"
            result["coverage"] = {
                "required_lessons": 28, "all_lessons_present": True,
                "all_domains_covered": True, "missing_lessons": [],
                "partial_lessons": [], "time_unverified_lessons": [],
            }
            result["data_quality_gate"] = {"lesson_15_passed": True}
            result["walk_forward_validation_gate"] = {"lesson_24_passed": True}
            result["previous_day_candle_evidence"] = {"both_components_usable": True}
            result["previous_day_learning_gate"] = {"lesson_26_passed": True}
            result["cross_lesson_overlap"] = {"deduplication_required": False}
            result["conflicts"] = {"domains_with_internal_conflict": []}
        if lesson == 30:
            result["integration_gate"] = "pass"
        stance = "supports" if lesson in {1, 2, 3} else "neutral"
        data[str(lesson)] = {
            "result":result, "status":"available", "stance":stance,
            "source_id":f"source-{lesson}", "observed_at_ms":NOW-100,
            "available_at_ms":NOW-50, "evidence_ids":[f"wrapper-evidence-{lesson}"],
            "event_ids":[],
        }
    return data


def test_lesson34_accepts_zero_as_a_strict_operational_limit():
    rows = [
        {"venue_id":"v1", "source_id":"s1", "last_heartbeat_ms":NOW,
         "available_at_ms":NOW, "sequence_gap_count":0,
         "rejected_message_count":0, "evidence_id":"zero-limit-v1"},
        {"venue_id":"v2", "source_id":"s2", "last_heartbeat_ms":NOW,
         "available_at_ms":NOW, "sequence_gap_count":0,
         "rejected_message_count":0, "evidence_id":"zero-limit-v2"},
    ]
    policy = {"available_at_ms":NOW, "max_age_ms":1_000, "min_venues":2,
              "max_heartbeat_age_ms":0, "max_sequence_gaps":0,
              "max_rejected_messages":0}
    out = analyze_venue_operational_health(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["operational_state"] == "healthy"
    assert out["degraded_venues"] == []
    assert out["stance"] == "neutral"
    assert out["directional_vote"] is False


def test_lesson34_rejects_malformed_and_duplicate_evidence_ids():
    rows = [
        {"venue_id":"v1", "source_id":"s1", "last_heartbeat_ms":NOW-100,
         "available_at_ms":NOW-50, "sequence_gap_count":0,
         "rejected_message_count":0, "evidence_id":"same-evidence"},
        {"venue_id":"v2", "source_id":"s2", "last_heartbeat_ms":NOW-100,
         "available_at_ms":NOW-50, "sequence_gap_count":0,
         "rejected_message_count":0, "evidence_id":"same-evidence"},
    ]
    policy = {"available_at_ms":NOW-50, "max_age_ms":1_000, "min_venues":2,
              "max_heartbeat_age_ms":500, "max_sequence_gaps":1,
              "max_rejected_messages":1}
    out = analyze_venue_operational_health(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_venue_health_evidence_id"

    rows[1]["evidence_id"] = "   "
    out = analyze_venue_operational_health(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_venue_health_evidence_id"


def test_lesson34_runner_exposes_degradation_without_direction_or_score():
    rows = [
        {"venue_id":"v1", "source_id":"s1", "last_heartbeat_ms":NOW-100,
         "available_at_ms":NOW-50, "sequence_gap_count":0,
         "rejected_message_count":0, "evidence_id":"health-1"},
        {"venue_id":"v2", "source_id":"s2", "last_heartbeat_ms":NOW-5_000,
         "available_at_ms":NOW-50, "sequence_gap_count":3,
         "rejected_message_count":2, "evidence_id":"health-2"},
    ]
    policy = {"available_at_ms":NOW-50, "max_age_ms":10_000, "min_venues":2,
              "max_heartbeat_age_ms":1_000, "max_sequence_gaps":1,
              "max_rejected_messages":1}
    out = run_lessons_31_to_35(
        {"venue_health":rows, "venue_health_policy":policy}, observed_at_ms=NOW
    )
    lesson = out["lessons"]["34"]
    assert lesson["status"] == "available"
    assert lesson["operational_state"] == "degraded"
    assert lesson["risk_context_only"] is True
    assert lesson["directional_vote"] is False
    assert lesson["stance"] == "neutral"
    assert lesson["score"] is None
    assert out["genesis_score"] is None
    assert out["real_orders_enabled"] is False



def test_lesson35_rejects_malformed_or_repeated_identity_entries_and_bad_availability_order():
    data = _all_34()
    data["1"]["evidence_ids"] = ["valid-evidence", "   "]
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert 1 in out["partial_lessons"]
    assert out["consensus_vote"] == "ABSTAIN"

    data = _all_34()
    data["1"]["event_ids"] = ["same-event", "same-event"]
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert 1 in out["partial_lessons"]

    data = _all_34()
    data["1"]["available_at_ms"] = NOW-200
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert 1 in out["time_invalid_lessons"]
    assert out["consensus_vote"] == "ABSTAIN"


def test_lesson35_domain_balanced_vote_requires_all_lessons_and_audit():
    out = coordinate_lessons_1_to_34(_all_34(), observed_at_ms=NOW)
    assert out["status"] == "available"
    assert out["consensus_vote"] == "SUPPORTS_EVIDENCE"
    assert out["vote_ready"] is True
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["independent_vote"] is False


def test_lesson35_blocks_on_missing_lesson_or_evidence_overlap():
    data = _all_34()
    del data["17"]
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert 17 in out["missing_lessons"]
    data = _all_34()
    data["4"]["evidence_ids"] = data["1"]["evidence_ids"]
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["overlap_audit"]["deduplication_required"] is True


def test_lesson35_mixed_domain_votes_never_become_approval():
    data = _all_34()
    data["2"]["stance"] = "contradicts"
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["consensus_vote"] == "MIXED"
    assert out["vote_ready"] is False
    assert out["verdict"] == "UNKNOWN"


def test_runner_never_invents_missing_evidence_or_turns_on_scoring():
    out = run_lessons_31_to_35({}, observed_at_ms=NOW)
    assert out["status"] == "shadow_only"
    assert out["lessons"]["31"]["status"] == "invalid_request"
    assert out["lessons"]["32"]["status"] == "invalid_request"
    assert out["lessons"]["35"]["vote_ready"] is False
    assert out["lessons"]["35"]["consensus_vote"] == "ABSTAIN"
    assert out["genesis_score"] is None
    assert out["real_orders_enabled"] is False


def test_lesson35_blocks_conflicting_votes_between_domains():
    data = _all_34()
    data["4"]["stance"] = "contradicts"
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["consensus_vote"] == "MIXED"
    assert out["vote_ready"] is False
    assert "CROSS_DOMAIN_VOTE_CONFLICT" in out["reason_codes"]


def test_lesson32_rejects_backdated_policy_availability():
    rows = [{"close_time_ms":NOW-3_000+i*500, "available_at_ms":NOW-3_000+i*500,
             "return_pct":v} for i,v in enumerate([1, -1, 0, -2, 1, -4])]
    policy = {"source_id":"returns", "instrument_id":"BTC-USDT",
              "available_at_ms":NOW-10_000, "max_age_ms":10_000,
              "min_samples":5, "confidence_level":0.8,
              "max_expected_shortfall_pct":2}
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "policy_availability_predates_observations"


def test_lesson35_blocks_when_lesson25_data_quality_or_walk_forward_gate_fails():
    data = _all_34()
    data["25"]["result"]["walk_forward_validation_gate"]["lesson_24_passed"] = False
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["lesson25_coordinator_present"] is False

def test_lesson35_rejects_wrapper_result_conflicts_and_preserves_nested_ids():
    data = _all_34()
    data["1"]["status"] = "partial"
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert 1 in out["partial_lessons"]

    data = _all_34()
    data["1"]["observed_at_ms"] = NOW-90
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert 1 in out["time_invalid_lessons"]

    data = _all_34()
    data["1"]["evidence_ids"] = []
    data["2"]["evidence_ids"] = ["evidence-1"]
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["overlap_audit"]["deduplication_required"] is True
    assert out["consensus_vote"] == "ABSTAIN"

def test_lesson35_exposes_source_time_evidence_and_event_provenance():
    data = _all_34()
    data["1"]["result"]["source_id"] = "nested-source-1"
    data["1"]["result"]["event_ids"] = ["nested-event-1"]
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    item = out["provenance_by_lesson"]["1"]
    assert item["source_ids"] == ["nested-source-1", "source-1"]
    assert item["observed_at_ms"] == NOW-100
    assert item["available_at_ms"] == NOW-50
    assert "evidence-1" in item["evidence_ids"]
    assert "wrapper-evidence-1" in item["evidence_ids"]
    assert item["event_ids"] == ["nested-event-1"]
    assert out["lessons_without_source_identity"] == []

def test_lesson35_requires_source_identity_for_every_lesson():
    data = _all_34()
    data["1"]["source_id"] = None
    data["1"]["result"]["source_id"] = None
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["lessons_without_source_identity"] == [1]
    assert "LESSON_SOURCE_IDENTITY_MISSING" in out["reason_codes"]

def test_lesson35_requires_evidence_identity_for_every_upstream_lesson():
    data = _all_34()
    data["1"]["evidence_ids"] = []
    data["1"]["result"]["evidence_ids"] = []
    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["lessons_without_evidence_identity"] == [1]
    assert "LESSON_EVIDENCE_IDENTITY_MISSING" in out["reason_codes"]
    assert out["evidence_ids"] == ["lesson35:aggregate"]

def test_lesson31_rejects_overflowed_auction_statistics():
    bars = [
        {"open_time_ms": NOW-3_000+i*1_000, "close_time_ms": NOW-2_000+i*1_000,
         "available_at_ms": NOW-2_000+i*1_000, "open": 9e307, "high": 9.5e307,
         "low": 8.5e307, "close": 9e307, "volume": 1e308,
         "evidence_id": f"auction-extreme-{i}"} for i in range(3)
    ]
    policy = {"source_id":"bars-feed", "instrument_id":"BTC-USDT",
              "interval_ms":1_000, "available_at_ms":NOW-1_000,
              "max_age_ms":5_000, "min_bars":3,
              "candidate_side":"long", "min_vwap_deviation_pct":0.1}
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson32_handles_expected_shortfall_sum_overflow_without_crashing():
    rows = [{"close_time_ms":NOW-8_000+i*1_000, "available_at_ms":NOW-8_000+i*1_000,
             "return_pct":-1e308, "evidence_id":f"extreme-ret-{i}"}
            for i in range(8)]
    policy = {"source_id":"returns", "instrument_id":"ETH-USDT",
              "available_at_ms":NOW-1_000, "max_age_ms":10_000,
              "min_samples":6, "confidence_level":0.75,
              "max_expected_shortfall_pct":2}
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson33_rejects_non_finite_peg_deviation_statistics():
    rows = [
        {"source_id":f"src-{i}", "venue_id":f"venue-{i}", "asset_id":"USDC",
         "quote_currency":"USD", "snapshot_time_ms":NOW-100,
         "available_at_ms":NOW-50, "price":price, "evidence_id":f"peg-extreme-{i}"}
        for i,price in enumerate([1e308, 1.1e308, 1.2e308])
    ]
    policy = {"asset_id":"USDC", "peg_currency":"USD", "target_price":1.0,
              "max_deviation_bps":10, "max_dispersion_bps":20,
              "available_at_ms":NOW-50, "max_age_ms":1_000,
              "min_sources":2, "min_venues":2}
    out = analyze_stablecoin_peg_integrity(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def _lesson31_inputs():
    bars = [
        {"open_time_ms": NOW-3_000+i*1_000,
         "close_time_ms": NOW-2_000+i*1_000,
         "available_at_ms": NOW-2_000+i*1_000,
         "open": 100+i, "high": 102+i, "low": 99+i,
         "close": 101+i, "volume": 10,
         "source_id": "bars-feed", "instrument_id": "BTC-USDT",
         "evidence_id": f"auction-{i}"}
        for i in range(3)
    ]
    policy = {"source_id": "bars-feed", "instrument_id": "BTC-USDT",
              "interval_ms": 1_000, "available_at_ms": NOW,
              "max_age_ms": 5_000, "min_bars": 3,
              "candidate_side": "long", "min_vwap_deviation_pct": 0.1}
    return bars, policy


def test_lesson31_policy_availability_must_cover_latest_bar():
    bars, policy = _lesson31_inputs()
    policy["available_at_ms"] = NOW - 1
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "policy_availability_predates_bars"


def test_lesson31_rejects_duplicate_evidence_and_source_or_instrument_mismatch():
    bars, policy = _lesson31_inputs()
    bars[2]["evidence_id"] = bars[1]["evidence_id"]
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_bar_evidence_id"

    bars, policy = _lesson31_inputs()
    bars[1]["source_id"] = "untrusted-feed"
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "bar_source_mismatch"

    bars, policy = _lesson31_inputs()
    bars[1]["instrument_id"] = "ETH-USDT"
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "bar_instrument_mismatch"


def test_lesson31_rejects_malformed_optional_identity_and_evidence_fields():
    bars, policy = _lesson31_inputs()
    bars[0]["source_id"] = ""
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_bar_source_identity"

    bars, policy = _lesson31_inputs()
    bars[0]["instrument_id"] = 123
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_bar_instrument_identity"

    bars, policy = _lesson31_inputs()
    bars[0]["evidence_id"] = ""
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_bar_evidence_id"


def test_lesson31_short_side_reverses_direction_without_creating_forecast():
    bars, policy = _lesson31_inputs()
    policy["candidate_side"] = "short"
    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["vwap_deviation_pct"] > 0
    assert out["side_aligned_deviation_pct"] < 0
    assert out["stance"] == "contradicts"
    assert out["no_forecast"] is True
    assert out["source_snapshot_cryptographically_authenticated"] is False


def test_lesson31_is_exposed_by_31_to_35_runner_without_score_or_order_side_effects():
    bars, policy = _lesson31_inputs()
    out = run_lessons_31_to_35({
        "auction_bars": bars,
        "auction_policy": policy,
    }, observed_at_ms=NOW)
    lesson31 = out["lessons"]["31"]
    assert lesson31["status"] == "available"
    assert lesson31["source_id"] == "bars-feed"
    assert lesson31["available_at_ms"] == NOW
    assert lesson31["score"] is None
    assert lesson31["no_forecast"] is True
    assert out["mode"] == "SHADOW_ONLY"
    assert out["genesis_score"] is None
    assert out["real_orders_enabled"] is False


def test_lesson32_rejects_duplicate_evidence_ids_and_malformed_explicit_identity():
    rows = [
        {"close_time_ms": NOW-5_000+i*500, "available_at_ms": NOW-5_000+i*500,
         "return_pct": value, "evidence_id": f"tail-{i}"}
        for i, value in enumerate([1, -1, 0, -2, 1, -4])
    ]
    policy = {"source_id":"returns", "instrument_id":"BTC-USDT",
              "available_at_ms":NOW-1_000, "max_age_ms":10_000,
              "min_samples":5, "confidence_level":0.8,
              "max_expected_shortfall_pct":2}
    rows[-1]["evidence_id"] = rows[-2]["evidence_id"]
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_return_evidence_id"

    rows[-1]["evidence_id"] = ""
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_return_evidence_id"


def test_lesson32_rejects_source_instrument_mismatch_and_impossible_simple_return():
    rows = [
        {"close_time_ms": NOW-5_000+i*500, "available_at_ms": NOW-5_000+i*500,
         "return_pct": value, "source_id":"returns", "instrument_id":"BTC-USDT",
         "evidence_id":f"tail-id-{i}"}
        for i, value in enumerate([1, -1, 0, -2, 1, -4])
    ]
    policy = {"source_id":"returns", "instrument_id":"BTC-USDT",
              "available_at_ms":NOW-1_000, "max_age_ms":10_000,
              "min_samples":5, "confidence_level":0.8,
              "max_expected_shortfall_pct":2}
    rows[2]["source_id"] = "other-feed"
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "return_source_mismatch"

    rows[2]["source_id"] = "returns"
    rows[2]["instrument_id"] = "ETH-USDT"
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "return_instrument_mismatch"

    rows[2]["instrument_id"] = "BTC-USDT"
    rows[2]["return_pct"] = -100.01
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "return_below_total_loss_floor"


def test_lesson32_discloses_derived_evidence_ids_and_tail_rank_rounding():
    rows = [
        {"close_time_ms":NOW-6_000+i*1_000, "available_at_ms":NOW-6_000+i*1_000,
         "return_pct":value}
        for i,value in enumerate([2, -1, 0, -2, 1, -5])
    ]
    policy = {"source_id":"returns", "instrument_id":"BTC-USDT",
              "available_at_ms":NOW-1_000, "max_age_ms":10_000,
              "min_samples":5, "confidence_level":0.8,
              "max_expected_shortfall_pct":2}
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["tail_observation_count"] == 2
    assert out["historical_var_pct"] == -2
    assert out["historical_expected_shortfall_pct"] == -3.5
    assert out["evidence_identity_mode"] == "derived_from_source_instrument_timestamp"
    assert out["derived_evidence_id_count"] == 6
    assert len(out["evidence_ids"]) == 6


def test_lesson32_mixed_evidence_identity_is_reported_without_claiming_attestation():
    rows = [
        {"close_time_ms":NOW-6_000+i*1_000, "available_at_ms":NOW-6_000+i*1_000,
         "return_pct":value, **({"evidence_id":f"explicit-{i}"} if i == 0 else {})}
        for i,value in enumerate([2, -1, 0, -2, 1, -5])
    ]
    policy = {"source_id":"returns", "instrument_id":"BTC-USDT",
              "available_at_ms":NOW-1_000, "max_age_ms":10_000,
              "min_samples":5, "confidence_level":0.8,
              "max_expected_shortfall_pct":2}
    out = analyze_downside_tail_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["evidence_identity_mode"] == "mixed_explicit_and_derived"
    assert out["derived_evidence_id_count"] == 5
    assert out["directional_vote"] is False


def test_runner_executes_lesson32_and_keeps_tail_risk_non_directional():
    rows = [
        {"close_time_ms":NOW-6_000+i*1_000, "available_at_ms":NOW-6_000+i*1_000,
         "return_pct":value, "evidence_id":f"runner-tail-{i}",
         "source_id":"returns-feed", "instrument_id":"SOL-USDT"}
        for i,value in enumerate([1, -1, 0, -2, 1, -6])
    ]
    payload = {
        "tail_returns": rows,
        "tail_policy": {
            "source_id":"returns-feed", "instrument_id":"SOL-USDT",
            "available_at_ms":NOW-1_000, "max_age_ms":10_000,
            "min_samples":5, "confidence_level":0.8,
            "max_expected_shortfall_pct":2,
        },
    }
    out = run_lessons_31_to_35(payload, observed_at_ms=NOW)
    lesson = out["lessons"]["32"]
    assert lesson["status"] == "available"
    assert lesson["instrument_id"] == "SOL-USDT"
    assert lesson["risk_context_only"] is True
    assert lesson["directional_vote"] is False
    assert lesson["stance"] == "neutral"
    assert lesson["score"] is None
    assert out["genesis_score"] is None
    assert out["real_orders_enabled"] is False



def _lesson33_inputs():
    rows = [
        {"source_id":f"source-{i}", "venue_id":f"venue-{i}", "asset_id":"USDC",
         "quote_currency":"USD", "snapshot_time_ms":NOW-100,
         "available_at_ms":NOW-50, "price":price, "evidence_id":f"peg-id-{i}"}
        for i,price in enumerate([0.9998, 1.0001, 0.9999])
    ]
    policy = {"asset_id":"USDC", "peg_currency":"USD", "target_price":1.0,
              "max_deviation_bps":10, "max_dispersion_bps":20,
              "available_at_ms":NOW-50, "max_age_ms":1_000,
              "min_sources":2, "min_venues":2}
    return rows, policy


def test_lesson33_rejects_duplicate_and_malformed_evidence_ids():
    rows, policy = _lesson33_inputs()
    rows[2]["evidence_id"] = rows[1]["evidence_id"]
    out = analyze_stablecoin_peg_integrity(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_peg_evidence_id"

    rows, policy = _lesson33_inputs()
    rows[0]["evidence_id"] = "   "
    out = analyze_stablecoin_peg_integrity(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_peg_evidence_id"


def test_lesson33_does_not_claim_source_independence_from_distinct_ids():
    rows, policy = _lesson33_inputs()
    for row in rows:
        row["source_id"] = "same-parent-feed"
    out = analyze_stablecoin_peg_integrity(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "peg_source_venue_or_freshness_coverage_failed"
    assert "independent_source_count" not in out

    rows, policy = _lesson33_inputs()
    out = analyze_stablecoin_peg_integrity(rows, observed_at_ms=NOW, policy=policy)
    assert out["distinct_source_id_count"] == 3
    assert out["source_independence"] == "not_verified"
    assert out["independence_cryptographically_verified"] is False


def test_lesson33_requires_policy_availability_to_cover_every_observation():
    rows, policy = _lesson33_inputs()
    rows[-1]["available_at_ms"] = NOW-10
    policy["available_at_ms"] = NOW-20
    out = analyze_stablecoin_peg_integrity(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "policy_availability_predates_observations"


def test_lesson33_runner_exposes_peg_risk_without_direction_or_score():
    rows, policy = _lesson33_inputs()
    out = run_lessons_31_to_35({"peg_observations":rows,"peg_policy":policy},
                              observed_at_ms=NOW)
    lesson = out["lessons"]["33"]
    assert lesson["status"] == "available"
    assert lesson["asset_id"] == "USDC"
    assert lesson["risk_context_only"] is True
    assert lesson["directional_vote"] is False
    assert lesson["stance"] == "neutral"
    assert lesson["score"] is None
    assert out["genesis_score"] is None
    assert out["real_orders_enabled"] is False

def test_lesson31_discloses_exact_aggregation_window_and_legacy_vwap_alias():
    bars = [
        {"open_time_ms": NOW-3_000+i*1_000, "close_time_ms": NOW-2_000+i*1_000,
         "available_at_ms": NOW-2_000+i*1_000, "open": 100+i, "high": 102+i,
         "low": 99+i, "close": 101+i, "volume": 10,
         "evidence_id": f"window-auction-{i}"} for i in range(3)
    ]
    policy = {"source_id":"bars-feed", "instrument_id":"BTC-USDT",
              "interval_ms":1_000, "available_at_ms":NOW,
              "max_age_ms":5_000, "min_bars":3,
              "candidate_side":"long", "min_vwap_deviation_pct":0.1}

    out = analyze_auction_value(bars, observed_at_ms=NOW, policy=policy)

    assert out["status"] == "available"
    assert out["aggregation_window_kind"] == "supplied_closed_bar_window"
    assert out["aggregation_window_start_time_ms"] == NOW-3_000
    assert out["aggregation_window_end_time_ms"] == NOW
    assert out["aggregation_window_duration_ms"] == 3_000
    assert out["window_vwap"] == out["session_vwap"]
    assert out["session_vwap_is_legacy_alias"] is True
    assert out["vwap_semantics"] == "volume_weighted_typical_price_across_supplied_closed_bars"

def test_lesson35_exposes_partial_valid_domain_evidence_without_unblocking_final_vote():
    data = _all_34()
    # Lesson 17 is not one of the three directional domains represented by
    # lessons 1-3. Its absence must not erase already valid, independent evidence.
    del data["17"]

    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)

    assert out["status"] == "partial"
    assert out["provisional_evidence_vote"] == "SUPPORTS_EVIDENCE"
    assert out["provisional_vote_domains"] == ["microstructure", "price_action", "risk"]
    assert out["provisional_vote_is_non_actionable"] is True
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["genesis_score"] is None
    assert out["affects_radar_membership"] is False
    assert out["affects_radar_order"] is False
    assert out["affects_radar_rank"] is False
    assert out["real_orders_enabled"] is False


def test_lesson35_partial_diagnostic_abstains_when_evidence_overlap_exists():
    data = _all_34()
    del data["17"]
    data["4"]["evidence_ids"] = data["1"]["evidence_ids"]

    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)

    assert out["provisional_evidence_vote"] == "ABSTAIN"
    assert out["provisional_vote_domains"] == []
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"


def test_lesson35_partial_lesson_ids_are_reported_once_when_multiple_checks_fail():
    data = _all_34()
    data["1"]["status"] = "partial"
    data["1"]["evidence_ids"] = ["valid-evidence", " "]

    out = coordinate_lessons_1_to_34(data, observed_at_ms=NOW)

    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["partial_lessons"].count(1) == 1
    assert out["available_lessons"] == 33
