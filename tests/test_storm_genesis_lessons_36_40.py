from backend.learning.storm_genesis_lessons_36_40 import (
    analyze_funding_pressure, analyze_options_volatility_surface,
    analyze_liquidity_resilience, analyze_spot_perpetual_basis,
    coordinate_lessons_1_to_39, run_lessons_36_to_40,
)

NOW = 1_800_000_000_000


def test_lesson36_funding_pressure_is_candidate_side_aware_and_multi_venue():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC-PERP",
         "funding_time_ms":NOW-100, "available_at_ms":NOW-50,
         "funding_rate_pct":0.08, "evidence_id":f"fund-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id":"BTC-PERP", "candidate_side":"long",
              "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_sources":2, "min_venues":2, "max_adverse_funding_pct":0.03}
    out = analyze_funding_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["stance"] == "contradicts"
    policy["candidate_side"] = "short"
    assert analyze_funding_pressure(rows, observed_at_ms=NOW, policy=policy)["stance"] == "neutral"


def test_lesson37_options_surface_requires_same_source_call_put_pairs_and_multiple_tenors():
    rows = _lesson37_rows()
    policy = _lesson37_policy()
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["stance"] == "neutral"
    assert out["risk_context_only"] is True
    assert out["directional_vote"] is False
    assert len(out["tenors"]) == 2
    assert all(tenor["source_pair_count"] == 2 for tenor in out["tenors"])
    assert out["source_ids"] == ["options-a", "options-b"]
    assert out["no_directional_price_forecast"] is True


def test_lesson38_liquidity_resilience_uses_unique_shocks_and_recovery_time():
    rows = [
        {"source_id":"depth-feed", "instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "event_id":f"shock-{i}",
         "pre_shock_snapshot_time_ms":NOW-5100+i*100, "shock_time_ms":NOW-5000+i*100, "post_shock_snapshot_time_ms":NOW-4000+i*100,
         "available_at_ms":NOW-3000, "pre_shock_depth":100,
         "post_shock_depth":40, "evidence_id":f"res-{i}"}
        for i in range(3)
    ]
    policy = {"instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "available_at_ms":NOW-3000,
              "max_age_ms":6000, "min_shocks":3,
              "min_recovery_ratio":0.8, "target_post_shock_delay_ms":1000}
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["liquidity_state"] == "poor_resilience"
    assert out["median_post_shock_observation_delay_ms"] == 1000
    assert out["stance"] == "neutral"
    assert out["risk_context_only"] is True
    assert out["directional_vote"] is False
    assert out["event_ids"] == ["shock-0", "shock-1", "shock-2"]


def test_lesson39_spot_perpetual_basis_requires_independent_venues():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"SOL",
         "snapshot_time_ms":NOW-100, "available_at_ms":NOW-50,
         "spot_price":100, "perpetual_price":101, "evidence_id":f"basis-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id":"SOL", "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_sources":2, "min_venues":2, "max_abs_basis_bps":30}
    out = analyze_spot_perpetual_basis(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["stance"] == "contradicts"
    assert out["median_basis_bps"] > 90


def _all_39():
    data = {}
    for lesson in range(1, 40):
        result = {"lesson":lesson, "status":"available", "stance":"neutral",
                  "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
                  "evidence_ids":[f"evidence-{lesson}"], "event_ids":[]}
        if lesson == 35:
            result["vote_ready"] = True
            result["role"] = "non_voting_final_domain_consensus_coordinator"
        data[str(lesson)] = {"result":result, "status":"available",
            "stance":"neutral", "source_id":f"source-{lesson}",
            "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
            "evidence_ids":[f"wrapper-{lesson}"], "event_ids":[]}
    for lesson in (1, 2, 3):
        data[str(lesson)]["stance"] = "supports"
    return data


def test_lesson40_requires_all_39_and_lesson35_ready_but_never_approves_trade():
    out = coordinate_lessons_1_to_39(_all_39(), observed_at_ms=NOW)
    assert out["status"] == "available"
    assert out["vote_ready"] is True
    assert out["consensus_vote"] == "SUPPORTS_EVIDENCE"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["independent_vote"] is False
    assert out["available_at_ms"] == NOW
    assert out["source_id"] == "storm_genesis_lesson_40_coordinator"
    assert out["source_ids"] == ["storm_genesis_lesson_40_coordinator"]
    assert out["real_orders_enabled"] is False


def test_lesson40_blocks_missing_or_overlapping_evidence():
    data = _all_39()
    del data["17"]
    out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert 17 in out["missing_lessons"]
    data = _all_39()
    data["4"]["evidence_ids"] = data["1"]["evidence_ids"]
    out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["overlap_audit"]["deduplication_required"] is True


def test_lesson40_blocks_when_lesson35_is_not_ready():
    data = _all_39()
    data["35"]["result"]["vote_ready"] = False
    out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert "LESSON_35_COORDINATION_NOT_READY" in out["reason_codes"]


def test_runner_does_not_invent_lesson36_to_39_data_or_enable_decisions():
    out = run_lessons_36_to_40({}, observed_at_ms=NOW)
    assert out["status"] == "shadow_only"
    assert out["lessons"]["36"]["status"] == "invalid_request"
    assert out["lessons"]["40"]["vote_ready"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False

def test_lesson40_rejects_wrapper_result_conflicts_and_preserves_nested_ids():
    data = _all_39()
    data["1"]["status"] = "partial"
    out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert 1 in out["partial_lessons"]

    data = _all_39()
    data["1"]["available_at_ms"] = NOW-40
    out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert 1 in out["time_invalid_lessons"]

    data = _all_39()
    data["1"]["evidence_ids"] = []
    data["2"]["evidence_ids"] = ["evidence-1"]
    out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
    assert out["overlap_audit"]["deduplication_required"] is True
    assert out["consensus_vote"] == "ABSTAIN"


def test_lesson40_rejects_malformed_and_duplicate_provenance_identity_lists():
    for field in ("source_ids", "evidence_ids", "event_ids"):
        data = _all_39()
        data["1"][field] = ["valid-id", "   "]
        out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
        assert out["vote_ready"] is False
        assert out["consensus_vote"] == "ABSTAIN"
        assert out["invalid_identity_lessons"] == [1]
        assert "LESSON_PROVENANCE_IDENTITY_MALFORMED_OR_DUPLICATED" in out["reason_codes"]

        data = _all_39()
        data["1"]["result"][field] = ["duplicate-id", "duplicate-id"]
        out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
        assert out["vote_ready"] is False
        assert out["consensus_vote"] == "ABSTAIN"
        assert out["invalid_identity_lessons"] == [1]
        assert "LESSON_PROVENANCE_IDENTITY_MALFORMED_OR_DUPLICATED" in out["reason_codes"]


def test_lesson40_exposes_source_time_evidence_and_event_provenance():
    data = _all_39()
    data["1"]["source_id"] = "wrapper-source-1"
    data["1"]["result"]["source_id"] = "nested-source-1"
    data["1"]["result"]["event_ids"] = ["nested-event-1"]
    out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
    item = out["provenance_by_lesson"]["1"]
    assert item["source_ids"] == ["nested-source-1", "wrapper-source-1"]
    assert item["observed_at_ms"] == NOW-100
    assert item["available_at_ms"] == NOW-50
    assert "evidence-1" in item["evidence_ids"]
    assert "wrapper-1" in item["evidence_ids"]
    assert item["event_ids"] == ["nested-event-1"]
    assert out["lessons_without_source_identity"] == []

def test_lesson40_requires_source_identity_for_every_lesson():
    data = _all_39()
    data["1"]["source_id"] = None
    data["1"]["result"]["source_id"] = None
    out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["lessons_without_source_identity"] == [1]
    assert "LESSON_SOURCE_IDENTITY_MISSING" in out["reason_codes"]

def test_lesson40_requires_evidence_identity_for_every_upstream_lesson():
    data = _all_39()
    data["1"]["evidence_ids"] = []
    data["1"]["result"]["evidence_ids"] = []
    out = coordinate_lessons_1_to_39(data, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["lessons_without_evidence_identity"] == [1]
    assert "LESSON_EVIDENCE_IDENTITY_MISSING" in out["reason_codes"]
    assert out["evidence_ids"] == ["lesson40:final-audit"]



def test_lesson36_funding_flows_through_36_to_40_runner_without_trade_approval():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC-PERP",
         "funding_time_ms":NOW-100, "available_at_ms":NOW-50,
         "funding_rate_pct":0.08, "evidence_id":f"fund-run-{i}"}
        for i in range(2)
    ]
    payload = {
        "funding_observations": rows,
        "funding_policy": {
            "instrument_id":"BTC-PERP", "candidate_side":"long",
            "available_at_ms":NOW-50, "max_age_ms":1000,
            "min_sources":2, "min_venues":2, "max_adverse_funding_pct":0.03,
        },
    }
    out = run_lessons_36_to_40(payload, observed_at_ms=NOW)
    lesson = out["lessons"]["36"]
    assert lesson["status"] == "available"
    assert lesson["stance"] == "contradicts"
    assert lesson["score"] is None
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_lesson36_rejects_malformed_and_duplicate_explicit_evidence_ids():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC-PERP",
         "funding_time_ms":NOW-100, "available_at_ms":NOW-50,
         "funding_rate_pct":0.01, "evidence_id":f"fund-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id":"BTC-PERP", "candidate_side":"long",
              "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_sources":2, "min_venues":2, "max_adverse_funding_pct":0.03}
    rows[0]["evidence_id"] = "   "
    out = analyze_funding_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_funding_evidence_id"

    rows[0]["evidence_id"] = "same-id"
    rows[1]["evidence_id"] = "same-id"
    out = analyze_funding_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_funding_evidence_id"


def test_lesson36_reports_derived_evidence_identity_without_claiming_source_independence():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC-PERP",
         "funding_time_ms":NOW-100, "available_at_ms":NOW-50,
         "funding_rate_pct":0.01}
        for i in range(2)
    ]
    policy = {"instrument_id":"BTC-PERP", "candidate_side":"long",
              "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_sources":2, "min_venues":2, "max_adverse_funding_pct":0.03}
    out = analyze_funding_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["evidence_identity_mode"] == "derived"
    assert out["derived_evidence_id_count"] == 2
    assert out["source_independence"] == "not_verified"
    assert out["no_forecast"] is True


def test_lesson36_rejects_non_finite_even_sample_funding_median():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC-PERP",
         "funding_time_ms":NOW-100, "available_at_ms":NOW-50,
         "funding_rate_pct":1.7e308, "evidence_id":f"fund-extreme-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id":"BTC-PERP", "candidate_side":"long",
              "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_sources":2, "min_venues":2, "max_adverse_funding_pct":0.03}
    out = analyze_funding_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson37_rejects_implied_volatility_above_policy_ceiling():
    rows = _lesson37_rows()
    rows[0]["implied_vol_pct"] = 1001
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=_lesson37_policy())
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_option_observation_or_iv_unit"


def test_lesson38_rejects_overflowed_liquidity_recovery_ratio():
    rows = [
        {"source_id":"depth-feed", "instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "event_id":f"shock-extreme-{i}",
         "pre_shock_snapshot_time_ms":NOW-5100+i*100, "shock_time_ms":NOW-5000+i*100, "post_shock_snapshot_time_ms":NOW-4000+i*100,
         "available_at_ms":NOW-3000, "pre_shock_depth":1e-308,
         "post_shock_depth":1e308, "evidence_id":f"res-extreme-{i}"}
        for i in range(3)
    ]
    policy = {"instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "available_at_ms":NOW-3000,
              "max_age_ms":6000, "min_shocks":3,
              "min_recovery_ratio":0.8, "target_post_shock_delay_ms":1000}
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson39_rejects_overflowed_spot_perpetual_basis():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"SOL",
         "snapshot_time_ms":NOW-100, "available_at_ms":NOW-50,
         "spot_price":1e-308, "perpetual_price":1e308,
         "evidence_id":f"basis-extreme-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id":"SOL", "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_sources":2, "min_venues":2, "max_abs_basis_bps":30}
    out = analyze_spot_perpetual_basis(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson37_rejects_malformed_and_duplicate_evidence_ids_and_reports_derivation():
    policy = _lesson37_policy()
    rows = _lesson37_rows()
    rows[0]["evidence_id"] = "   "
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_options_evidence_id"

    rows = _lesson37_rows()
    rows[0]["evidence_id"] = "duplicate"
    rows[1]["evidence_id"] = "duplicate"
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_options_evidence_id"

    rows = _lesson37_rows()
    for row in rows:
        row.pop("evidence_id", None)
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["evidence_identity_mode"] == "derived"
    assert out["derived_evidence_id_count"] == 8
    assert out["source_independence"] == "not_verified"


def test_lesson37_options_surface_flows_through_runner_without_directional_or_trade_approval():
    payload = {
        "options_observations": _lesson37_rows(),
        "options_policy": _lesson37_policy(),
    }
    out = run_lessons_36_to_40(payload, observed_at_ms=NOW)
    lesson = out["lessons"]["37"]
    assert lesson["status"] == "available"
    assert lesson["stance"] == "neutral"
    assert lesson["score"] is None
    assert lesson["risk_context_only"] is True
    assert lesson["directional_vote"] is False
    assert lesson["no_directional_price_forecast"] is True
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def _lesson37_rows():
    rows = []
    for expiry, call_iv, put_iv in ((NOW+10_000, 40, 48), (NOW+20_000, 38, 45)):
        for source, shift in (("options-a", 0), ("options-b", 1)):
            rows.extend([
                {"source_id":source, "instrument_id":"BTC",
                 "contract_id":f"BTC-{expiry}-{source}-C", "implied_vol_unit":"percent",
                 "option_type":"call", "snapshot_time_ms":NOW-100,
                 "available_at_ms":NOW-50, "expiry_time_ms":expiry,
                 "delta":0.25, "implied_vol_pct":call_iv+shift,
                 "evidence_id":f"{source}-call-{expiry}"},
                {"source_id":source, "instrument_id":"BTC",
                 "contract_id":f"BTC-{expiry}-{source}-P", "implied_vol_unit":"percent",
                 "option_type":"put", "snapshot_time_ms":NOW-100,
                 "available_at_ms":NOW-50, "expiry_time_ms":expiry,
                 "delta":-0.25, "implied_vol_pct":put_iv+shift,
                 "evidence_id":f"{source}-put-{expiry}"},
            ])
    return rows


def _lesson37_policy():
    return {"instrument_id":"BTC", "available_at_ms":NOW-50, "max_age_ms":1000,
            "min_sources":2, "min_tenors":2, "max_abs_skew_pct":5,
            "max_front_back_inversion_pct":5, "max_25d_delta_distance":0.05,
            "max_snapshot_skew_ms":100}


def test_lesson37_requires_all_inputs_fresh_and_25d_delta_near_target():
    rows = _lesson37_rows()
    rows[0]["snapshot_time_ms"] = NOW-5000
    rows[0]["available_at_ms"] = NOW-4900
    rows[1]["snapshot_time_ms"] = NOW-5000
    rows[1]["available_at_ms"] = NOW-4900
    policy = _lesson37_policy()
    policy["available_at_ms"] = NOW-50
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "options_surface_coverage_or_freshness_failed"

    rows = _lesson37_rows()
    rows[0]["delta"] = 0.60
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=_lesson37_policy())
    assert out["status"] == "partial"
    assert out["reason"] == "options_surface_coverage_or_freshness_failed"


def test_lesson37_excludes_call_put_pairs_with_misaligned_snapshots():
    rows = _lesson37_rows()
    for row in rows:
        if row["option_type"] == "put":
            row["snapshot_time_ms"] = NOW-1000
            row["available_at_ms"] = NOW-900
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=_lesson37_policy())
    assert out["status"] == "partial"
    assert out["reason"] == "options_surface_coverage_or_freshness_failed"
    assert out["qualified_tenor_count"] == 0
    assert len(out["excluded_source_pairs"]) == 4


def test_lesson37_counts_only_sources_used_in_valid_25d_pairs():
    rows = _lesson37_rows()
    rows.append({"source_id":"orphan-source", "instrument_id":"BTC",
                 "contract_id":"BTC-orphan-C", "implied_vol_unit":"percent",
                 "option_type":"call", "snapshot_time_ms":NOW-100, "available_at_ms":NOW-50,
                 "expiry_time_ms":NOW+30_000, "delta":0.25, "implied_vol_pct":35,
                 "evidence_id":"orphan-call"})
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=_lesson37_policy())
    assert out["status"] == "available"
    assert out["source_ids"] == ["options-a", "options-b"]
    assert out["freshness_basis"] == "oldest_contributing_option_snapshot"


def test_lesson36_freshness_requires_oldest_funding_observation_to_be_in_window():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC-PERP",
         "funding_time_ms":NOW-100, "available_at_ms":NOW-50,
         "funding_rate_pct":0.01, "evidence_id":f"fresh-fund-{i}"}
        for i in range(2)
    ]
    rows[0]["funding_time_ms"] = NOW-5000
    rows[0]["available_at_ms"] = NOW-4900
    policy = {"instrument_id":"BTC-PERP", "candidate_side":"long",
              "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_sources":2, "min_venues":2, "max_adverse_funding_pct":0.03}
    out = analyze_funding_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "funding_coverage_or_freshness_failed"


def test_lesson38_requires_oldest_recovery_event_to_be_fresh():
    rows = [
        {"source_id":"depth-feed", "instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "event_id":f"freshness-{i}",
         "pre_shock_snapshot_time_ms":NOW-6100 if i == 0 else NOW-2100+i*100,
         "shock_time_ms":NOW-6000 if i == 0 else NOW-2000+i*100,
         "post_shock_snapshot_time_ms":NOW-5000 if i == 0 else NOW-1000+i*100,
         "available_at_ms":NOW-500 if i == 0 else NOW-100,
         "pre_shock_depth":100, "post_shock_depth":95, "evidence_id":f"freshness-e-{i}"}
        for i in range(3)
    ]
    policy = {"instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "available_at_ms":NOW-100,
              "max_age_ms":3000, "min_shocks":3,
              "min_recovery_ratio":0.8, "target_post_shock_delay_ms":1000}
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "shock_sample_or_freshness_failed"
    assert out["freshness_basis"] == "oldest_pre_or_post_shock_snapshot"


def test_lesson38_rejects_malformed_and_duplicate_evidence_ids():
    rows = [
        {"source_id":"depth-feed", "instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "event_id":f"evidence-{i}",
         "pre_shock_snapshot_time_ms":NOW-5100+i*100, "shock_time_ms":NOW-5000+i*100, "post_shock_snapshot_time_ms":NOW-4000+i*100,
         "available_at_ms":NOW-3000, "pre_shock_depth":100,
         "post_shock_depth":90, "evidence_id":f"depth-e-{i}"}
        for i in range(3)
    ]
    policy = {"instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "available_at_ms":NOW-3000,
              "max_age_ms":6000, "min_shocks":3,
              "min_recovery_ratio":0.8, "target_post_shock_delay_ms":1000}
    rows[0]["evidence_id"] = " "
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_liquidity_evidence_id"

    rows[0]["evidence_id"] = "duplicate"
    rows[1]["evidence_id"] = "duplicate"
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_liquidity_evidence_id"


def test_lesson40_excludes_lesson38_liquidity_risk_context_from_directional_domains():
    lessons = _all_39()
    lessons["38"]["stance"] = "supports"
    out = coordinate_lessons_1_to_39(lessons, observed_at_ms=NOW)
    assert "liquidity_resilience" not in out["domain_votes"]
    assert 38 not in [n for domain in out["domain_votes"].values()
                      for n in domain["supports"] + domain["contradicts"]]


def test_lesson37_requires_explicit_percent_units_and_unique_contract_identity():
    rows = _lesson37_rows()
    rows[0].pop("implied_vol_unit")
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=_lesson37_policy())
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_option_observation_or_iv_unit"

    rows = _lesson37_rows()
    rows[0]["implied_vol_unit"] = "decimal"
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=_lesson37_policy())
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_option_observation_or_iv_unit"

    rows = _lesson37_rows()
    rows[1]["contract_id"] = rows[0]["contract_id"]
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=_lesson37_policy())
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_option_contract"


def test_lesson37_selects_nearest_25d_contract_per_source_and_expiry():
    rows = _lesson37_rows()
    for source in ("options-a", "options-b"):
        rows.append({
            "source_id":source, "instrument_id":"BTC",
            "contract_id":f"BTC-{source}-far-call", "implied_vol_unit":"percent",
            "option_type":"call", "snapshot_time_ms":NOW-100,
            "available_at_ms":NOW-50, "expiry_time_ms":NOW+10_000,
            "delta":0.40, "implied_vol_pct":90, "evidence_id":f"{source}-far-call",
        })
    out = analyze_options_volatility_surface(rows, observed_at_ms=NOW, policy=_lesson37_policy())
    assert out["status"] == "available"
    assert all(pair["call_contract_id"].endswith("-C") for pair in out["tenors"][0]["source_pairs"])


def test_lesson38_flows_through_runner_as_risk_only_without_trade_approval():
    shocks = [
        {"source_id":"depth-feed", "instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "event_id":f"runner-shock-{i}",
         "pre_shock_snapshot_time_ms":NOW-5100+i*100, "shock_time_ms":NOW-5000+i*100, "post_shock_snapshot_time_ms":NOW-4000+i*100,
         "available_at_ms":NOW-3000, "pre_shock_depth":100,
         "post_shock_depth":40, "evidence_id":f"runner-depth-{i}"}
        for i in range(3)
    ]
    payload = {
        "liquidity_shocks": shocks,
        "resilience_policy": {
            "instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps", "available_at_ms":NOW-3000,
            "max_age_ms":6000, "min_shocks":3,
            "min_recovery_ratio":0.8, "target_post_shock_delay_ms":1000,
        },
    }
    out = run_lessons_36_to_40(payload, observed_at_ms=NOW)
    lesson = out["lessons"]["38"]
    assert lesson["status"] == "available"
    assert lesson["liquidity_state"] == "poor_resilience"
    assert lesson["stance"] == "neutral"
    assert lesson["risk_context_only"] is True
    assert lesson["directional_vote"] is False
    assert lesson["score"] is None
    assert out["lessons"]["40"]["genesis_score"] is None
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_lesson38_counts_unique_shock_events_not_source_observations():
    rows = []
    for event_index in range(2):
        for source_index in range(3):
            event = f"canonical-shock-{event_index}"
            rows.append({
                "source_id":f"depth-feed-{source_index}",
                "instrument_id":"ETH-USDT",
                "depth_metric_id":"quote_notional_within_50bps",
                "event_id":event,
                "pre_shock_snapshot_time_ms":NOW-5100+event_index*100,
                "shock_time_ms":NOW-5000+event_index*100,
                "post_shock_snapshot_time_ms":NOW-4000+event_index*100,
                "available_at_ms":NOW-3000,
                "pre_shock_depth":100,
                "post_shock_depth":90,
                "evidence_id":f"{event}-{source_index}",
            })
    policy = {
        "instrument_id":"ETH-USDT",
        "depth_metric_id":"quote_notional_within_50bps",
        "available_at_ms":NOW-3000, "max_age_ms":6000,
        "min_shocks":3, "min_recovery_ratio":0.8,
        "target_post_shock_delay_ms":1000,
    }
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["shock_count"] == 2
    assert out["observation_count"] == 6


def test_lesson38_aggregates_multiple_sources_within_each_unique_event():
    rows = []
    for event_index in range(3):
        event = f"canonical-shock-{event_index}"
        for source_index, recovered_depth in enumerate((70, 90)):
            rows.append({
                "source_id":f"depth-feed-{source_index}",
                "instrument_id":"ETH-USDT",
                "depth_metric_id":"quote_notional_within_50bps",
                "event_id":event,
                "pre_shock_snapshot_time_ms":NOW-5100+event_index*100,
                "shock_time_ms":NOW-5000+event_index*100,
                "post_shock_snapshot_time_ms":NOW-4000+event_index*100,
                "available_at_ms":NOW-3000,
                "pre_shock_depth":100,
                "post_shock_depth":recovered_depth,
                "evidence_id":f"{event}-{source_index}",
            })
    policy = {
        "instrument_id":"ETH-USDT",
        "depth_metric_id":"quote_notional_within_50bps",
        "available_at_ms":NOW-3000, "max_age_ms":6000,
        "min_shocks":3, "min_recovery_ratio":0.8,
        "target_post_shock_delay_ms":1000,
    }
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["shock_count"] == 3
    assert out["observation_count"] == 6
    assert out["source_count"] == 2
    assert out["median_depth_recovery_ratio"] == 0.8
    assert out["median_post_shock_observation_delay_ms"] == 1000
    assert out["measured_at_fixed_post_shock_horizon"] is True
    assert out["event_source_counts"] == {
        "canonical-shock-0":2, "canonical-shock-1":2, "canonical-shock-2":2
    }


def test_lesson38_requires_pre_shock_snapshot_freshness_and_matching_depth_metric():
    rows = [
        {"source_id":"depth-feed", "instrument_id":"ETH-USDT",
         "depth_metric_id":"quote_notional_within_50bps", "event_id":f"baseline-{i}",
         "pre_shock_snapshot_time_ms":NOW-4000,
         "shock_time_ms":NOW-3000, "post_shock_snapshot_time_ms":NOW-2000,
         "available_at_ms":NOW-50, "pre_shock_depth":100,
         "post_shock_depth":95, "evidence_id":f"baseline-e-{i}"}
        for i in range(3)
    ]
    policy = {"instrument_id":"ETH-USDT",
              "depth_metric_id":"quote_notional_within_50bps",
              "available_at_ms":NOW-50, "max_age_ms":2000,
              "max_pre_shock_gap_ms":1500, "min_shocks":3,
              "min_recovery_ratio":0.8, "target_post_shock_delay_ms":1000}
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["freshness_basis"] == "oldest_pre_or_post_shock_snapshot"

    rows = [
        {"source_id":"depth-feed", "instrument_id":"ETH-USDT",
         "depth_metric_id":"base_quantity_within_50bps", "event_id":f"metric-{i}",
         "pre_shock_snapshot_time_ms":NOW-5100+i*100,
         "shock_time_ms":NOW-5000+i*100, "post_shock_snapshot_time_ms":NOW-4000+i*100,
         "available_at_ms":NOW-3000, "pre_shock_depth":100,
         "post_shock_depth":95, "evidence_id":f"metric-e-{i}"}
        for i in range(3)
    ]
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_or_duplicate_liquidity_shock"


def test_lesson38_rejects_mixed_post_shock_observation_horizons():
    rows = [
        {"source_id":"depth-feed", "instrument_id":"ETH-USDT",
         "depth_metric_id":"quote_notional_within_50bps", "event_id":f"horizon-{i}",
         "pre_shock_snapshot_time_ms":NOW-5100+i*100,
         "shock_time_ms":NOW-5000+i*100,
         "post_shock_snapshot_time_ms":NOW-4000+i*100+(100 if i == 2 else 0),
         "available_at_ms":NOW-3000, "pre_shock_depth":100,
         "post_shock_depth":90, "evidence_id":f"horizon-e-{i}"}
        for i in range(3)
    ]
    policy = {
        "instrument_id":"ETH-USDT", "depth_metric_id":"quote_notional_within_50bps",
        "available_at_ms":NOW-3000, "max_age_ms":6000,
        "max_pre_shock_gap_ms":500, "min_shocks":3,
        "min_recovery_ratio":0.8, "target_post_shock_delay_ms":1000,
        "post_shock_delay_tolerance_ms":20,
    }
    out = analyze_liquidity_resilience(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_or_duplicate_liquidity_shock"


def test_lesson39_rejects_malformed_and_duplicate_evidence_ids_and_reports_derivation():
    policy = {"instrument_id":"SOL", "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_sources":2, "min_venues":2, "max_abs_basis_bps":30}
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"SOL",
         "snapshot_time_ms":NOW-100, "available_at_ms":NOW-50,
         "spot_price":100, "perpetual_price":101, "evidence_id":f"basis-{i}"}
        for i in range(2)
    ]
    rows[0]["evidence_id"] = "   "
    out = analyze_spot_perpetual_basis(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_basis_evidence_id"

    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"SOL",
         "snapshot_time_ms":NOW-100, "available_at_ms":NOW-50,
         "spot_price":100, "perpetual_price":101, "evidence_id":"duplicate"}
        for i in range(2)
    ]
    out = analyze_spot_perpetual_basis(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_basis_evidence_id"

    for row in rows:
        row.pop("evidence_id", None)
    out = analyze_spot_perpetual_basis(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["evidence_identity_mode"] == "derived"
    assert out["derived_evidence_id_count"] == 2
