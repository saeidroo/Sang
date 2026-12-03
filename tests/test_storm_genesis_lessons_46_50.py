import math

from backend.learning.storm_genesis_lessons_46_50 import (
    analyze_realized_volatility_shock, analyze_funding_dispersion,
    analyze_liquidation_oi_stress, analyze_cross_venue_depth_fragmentation,
    coordinate_lessons_1_to_49, run_lessons_46_to_50,
)

NOW = 1_800_000_000_000


def test_lesson46_uses_only_closed_bars_and_detects_volatility_shock():
    closes = [100.0]
    for i in range(5):
        closes.append(closes[-1] * (1.001 if i % 2 else 0.999))
    for i in range(4):
        closes.append(closes[-1] * (1.02 if i % 2 else 0.98))
    rows = [{"source_id": "ohlcv-a", "instrument_id": "BTC",
             "close_time_ms": NOW-1000+idx, "available_at_ms": NOW-10,
             "close": close, "is_closed": True, "evidence_id": f"bar-{idx}"}
            for idx, close in enumerate(closes)]
    policy = {"instrument_id": "BTC", "available_at_ms": NOW-10,
              "max_age_ms": 1000, "recent_bars": 4, "baseline_bars": 5,
              "shock_ratio_threshold": 2}
    out = analyze_realized_volatility_shock(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["volatility_regime"] == "shock"
    assert out["directional_vote"] is False
    rows[-1]["is_closed"] = False
    assert analyze_realized_volatility_shock(rows, observed_at_ms=NOW,
                                             policy=policy)["status"] == "invalid_data"


def test_lesson47_measures_funding_dispersion_not_direction():
    rows = [
        {"source_id": f"feed-{i}", "venue_id": f"venue-{i}", "instrument_id": "ETH-PERP",
         "funding_time_ms": NOW-100, "available_at_ms": NOW-50,
         "funding_rate": rate, "funding_interval_minutes": 480, "evidence_id": f"fund-{i}"}
        for i, rate in enumerate([0.001, 0.004, -0.001])
    ]
    policy = {"instrument_id": "ETH-PERP", "funding_interval_minutes": 480,
              "available_at_ms": NOW-50, "max_age_ms": 1000,
              "min_venues": 3, "max_time_skew_ms": 200, "max_abs_dispersion": 0.002}
    out = analyze_funding_dispersion(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["dispersion_regime"] == "dislocated"
    assert out["stance"] == "neutral"


def test_lesson48_is_derived_and_non_voting():
    l41 = {"status": "available", "observed_at_ms": NOW-100,
           "available_at_ms": NOW-50, "instrument_id": "BTC-PERP",
           "long_liquidation_notional": 100, "short_liquidation_notional": 50,
           "source_ids": ["liq-a"], "evidence_ids": ["liq-e"]}
    l42 = {"status": "available", "observed_at_ms": NOW-100,
           "available_at_ms": NOW-50, "instrument_id": "BTC-PERP",
           "median_open_interest": 10000, "source_ids": ["oi-a"],
           "evidence_ids": ["oi-e"]}
    out = analyze_liquidation_oi_stress(l41, l42, observed_at_ms=NOW)
    assert out["status"] == "available"
    assert out["liquidation_to_open_interest_ratio"] == 0.015
    assert out["independent_vote"] is False
    assert out["new_market_observation"] is False


def test_lesson49_measures_cross_venue_depth_fragmentation():
    rows = [
        {"source_id": f"feed-{i}", "venue_id": f"venue-{i}", "instrument_id": "BTC",
         "snapshot_time_ms": NOW-100, "available_at_ms": NOW-50,
         "bid_depth": depth/2, "ask_depth": depth/2, "evidence_id": f"depth-{i}"}
        for i, depth in enumerate([100, 100, 500])
    ]
    policy = {"instrument_id": "BTC", "available_at_ms": NOW-50,
              "max_age_ms": 1000, "max_time_skew_ms": 200, "min_venues": 3, "max_depth_cv": 0.5}
    out = analyze_cross_venue_depth_fragmentation(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["fragmentation_regime"] == "fragmented"
    assert out["directional_vote"] is False


def _all_49():
    results = {}
    for lesson in range(1, 50):
        item = {"lesson": lesson, "status": "available", "stance": "neutral",
                "observed_at_ms": NOW-100, "available_at_ms": NOW-50,
                "source_id": f"source-{lesson}", "source_ids": [f"source-{lesson}"],
                "evidence_ids": [f"evidence-{lesson}"], "event_ids": []}
        if lesson == 45:
            item["audit_ready"] = True
        results[str(lesson)] = item
    return results


def test_lesson50_requires_all_prior_lessons_and_lesson45_audit():
    out = coordinate_lessons_1_to_49(_all_49(), observed_at_ms=NOW)
    assert out["audit_ready"] is True
    assert out["independent_vote"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"

    results = _all_49()
    results["7"]["evidence_ids"] = ["evidence-1"]
    blocked = coordinate_lessons_1_to_49(results, observed_at_ms=NOW)
    assert blocked["audit_ready"] is False

    results = _all_49()
    results["45"]["audit_ready"] = False
    assert coordinate_lessons_1_to_49(results, observed_at_ms=NOW)["audit_ready"] is False


def test_lesson48_derived_view_does_not_double_count_underlying_evidence():
    results = _all_49()
    results["41"]["evidence_ids"] = ["raw-41"]
    results["42"]["evidence_ids"] = ["raw-42"]
    results["48"]["evidence_ids"] = ["lesson48:derived:lessons41-42"]
    assert coordinate_lessons_1_to_49(results, observed_at_ms=NOW)["audit_ready"] is True


def test_runner_and_full_pipeline_remain_shadow_only():
    result = run_lessons_46_to_50({}, observed_at_ms=NOW)
    assert result["status"] == "shadow_only"
    assert result["lessons"]["46"]["status"] == "invalid_request"
    assert result["audit_ready"] is False
    assert result["genesis_score"] is None
    assert result["verdict"] == "UNKNOWN"
    assert result["real_orders_enabled"] is False

    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence
    full = run_full_genesis_evidence({"observed_at_ms": NOW})
    assert "46" in full["lesson_46_to_49"]
    assert "49" in full["lesson_46_to_49"]
    assert full["lesson_50_final_audit"]["lesson"] == 50
    assert full["lesson_50_audit_ready"] is False
    assert full["genesis_score"] is None
    assert full["verdict"] == "UNKNOWN"


def test_lesson46_rejects_cross_source_or_duplicate_close_time_series():
    rows = [{"source_id": "feed-a", "instrument_id": "BTC",
             "close_time_ms": NOW-1000+i, "available_at_ms": NOW-10,
             "close": 100+i, "is_closed": True} for i in range(10)]
    policy = {"instrument_id": "BTC", "available_at_ms": NOW-10,
              "max_age_ms": 2000, "recent_bars": 3, "baseline_bars": 5,
              "shock_ratio_threshold": 2}
    mixed = [dict(r) for r in rows]
    mixed[-1]["source_id"] = "feed-b"
    assert analyze_realized_volatility_shock(
        mixed, observed_at_ms=NOW, policy=policy)["reason"] == "mixed_bar_sources_require_reconciliation"
    duplicate_time = [dict(r) for r in rows]
    duplicate_time[-1]["close_time_ms"] = duplicate_time[-2]["close_time_ms"]
    assert analyze_realized_volatility_shock(
        duplicate_time, observed_at_ms=NOW, policy=policy)["status"] == "invalid_data"


def test_lesson47_requires_matching_funding_interval_and_bounded_venue_skew():
    rows = [{"source_id": f"f{i}", "venue_id": f"v{i}", "instrument_id": "ETH-PERP",
             "funding_time_ms": NOW-100-i*100, "available_at_ms": NOW-50,
             "funding_rate": 0.001*i, "funding_interval_minutes": 480}
            for i in range(3)]
    policy = {"instrument_id": "ETH-PERP", "funding_interval_minutes": 480,
              "available_at_ms": NOW-50, "max_age_ms": 1000,
              "max_time_skew_ms": 500, "min_venues": 3, "max_abs_dispersion": 0.01}
    assert analyze_funding_dispersion(rows, observed_at_ms=NOW, policy=policy)["status"] == "available"
    bad_interval = [dict(r) for r in rows]
    bad_interval[0]["funding_interval_minutes"] = 60
    assert analyze_funding_dispersion(bad_interval, observed_at_ms=NOW, policy=policy)["status"] == "invalid_data"
    bad_skew = [dict(r) for r in rows]
    bad_skew[-1]["funding_time_ms"] = NOW-900
    assert analyze_funding_dispersion(bad_skew, observed_at_ms=NOW, policy=policy)["status"] == "partial"


def test_lesson49_rejects_cross_venue_depth_snapshots_outside_time_skew():
    rows = [{"source_id": f"f{i}", "venue_id": f"v{i}", "instrument_id": "BTC",
             "snapshot_time_ms": NOW-100-i*100, "available_at_ms": NOW-50,
             "bid_depth": 50, "ask_depth": 50} for i in range(3)]
    policy = {"instrument_id": "BTC", "available_at_ms": NOW-50,
              "max_age_ms": 1000, "max_time_skew_ms": 500,
              "min_venues": 3, "max_depth_cv": 0.5}
    assert analyze_cross_venue_depth_fragmentation(
        rows, observed_at_ms=NOW, policy=policy)["status"] == "available"
    rows[-1]["snapshot_time_ms"] = NOW-900
    assert analyze_cross_venue_depth_fragmentation(
        rows, observed_at_ms=NOW, policy=policy)["status"] == "partial"

def test_lesson46_log_returns_do_not_overflow_intermediate_price_ratio():
    closes = [1e-308, 1e308, 1e-308, 1e308, 1e-308, 1e308, 1e-308]
    rows = [
        {"source_id":"single-candle-feed", "instrument_id":"BTC",
         "close_time_ms":NOW-7_000+i*1_000, "available_at_ms":NOW-7_000+i*1_000,
         "close":value, "is_closed":True, "evidence_id":f"extreme-bar-{i}"}
        for i,value in enumerate(closes)
    ]
    policy = {"instrument_id":"BTC", "available_at_ms":NOW-1_000,
              "max_age_ms":10_000, "recent_bars":2, "baseline_bars":3,
              "shock_ratio_threshold":1.5}
    out = analyze_realized_volatility_shock(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert math.isfinite(out["volatility_shock_ratio"])


def test_lesson47_rejects_overflowed_funding_dispersion():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC-PERP",
         "funding_time_ms":NOW-100, "available_at_ms":NOW-50,
         "funding_interval_minutes":480, "funding_rate":rate,
         "evidence_id":f"fund-disp-extreme-{i}"}
        for i,rate in enumerate([-1e308, 1e308])
    ]
    policy = {"instrument_id":"BTC-PERP", "funding_interval_minutes":480,
              "available_at_ms":NOW-50, "max_age_ms":1000,
              "max_time_skew_ms":100, "min_venues":2, "max_abs_dispersion":0.1}
    out = analyze_funding_dispersion(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson48_rejects_overflowed_liquidation_to_oi_ratio():
    lesson41 = {"status":"available", "instrument_id":"BTC-PERP",
                "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
                "long_liquidation_notional":1e308, "short_liquidation_notional":1e308,
                "source_ids":["liq"], "evidence_ids":["liq-1"]}
    lesson42 = {"status":"available", "instrument_id":"BTC-PERP",
                "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
                "median_open_interest":1e-308,
                "source_ids":["oi"], "evidence_ids":["oi-1"]}
    out = analyze_liquidation_oi_stress(lesson41, lesson42, observed_at_ms=NOW)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson49_rejects_overflowed_cross_venue_depth():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC",
         "snapshot_time_ms":NOW-100+i, "available_at_ms":NOW-50,
         "bid_depth":1e308, "ask_depth":1e308, "evidence_id":f"depth-extreme-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id":"BTC", "available_at_ms":NOW-50,
              "max_age_ms":1000, "max_time_skew_ms":100,
              "min_venues":2, "max_depth_cv":0.5}
    out = analyze_cross_venue_depth_fragmentation(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lessons_47_and_49_require_every_venue_observation_to_be_fresh():
    funding = [
        {"source_id": "f-old", "venue_id": "v-old", "instrument_id": "ETH-PERP",
         "funding_time_ms": NOW-5000, "available_at_ms": NOW-4990,
         "funding_rate": 0.001, "funding_interval_minutes": 480, "evidence_id": "fund-old"},
        {"source_id": "f-new", "venue_id": "v-new", "instrument_id": "ETH-PERP",
         "funding_time_ms": NOW-100, "available_at_ms": NOW-90,
         "funding_rate": 0.002, "funding_interval_minutes": 480, "evidence_id": "fund-new"},
    ]
    funding_policy = {"instrument_id": "ETH-PERP", "funding_interval_minutes": 480,
                     "available_at_ms": NOW-90, "max_age_ms": 1000,
                     "max_time_skew_ms": 10000, "min_venues": 2,
                     "max_abs_dispersion": 0.01}
    assert analyze_funding_dispersion(
        funding, observed_at_ms=NOW, policy=funding_policy)["status"] == "partial"

    depth = [
        {"source_id": "d-old", "venue_id": "v-old", "instrument_id": "BTC",
         "snapshot_time_ms": NOW-5000, "available_at_ms": NOW-4990,
         "bid_depth": 50, "ask_depth": 50, "evidence_id": "depth-old"},
        {"source_id": "d-new", "venue_id": "v-new", "instrument_id": "BTC",
         "snapshot_time_ms": NOW-100, "available_at_ms": NOW-90,
         "bid_depth": 60, "ask_depth": 40, "evidence_id": "depth-new"},
    ]
    depth_policy = {"instrument_id": "BTC", "available_at_ms": NOW-90,
                    "max_age_ms": 1000, "max_time_skew_ms": 10000,
                    "min_venues": 2, "max_depth_cv": 0.5}
    assert analyze_cross_venue_depth_fragmentation(
        depth, observed_at_ms=NOW, policy=depth_policy)["status"] == "partial"


def test_lessons_46_47_and_49_reject_malformed_or_duplicate_evidence_ids():
    bars = [{"source_id": "ohlcv", "instrument_id": "BTC",
             "close_time_ms": NOW-1000+i, "available_at_ms": NOW-10,
             "close": 100+i, "is_closed": True,
             "evidence_id": "same-bar-id"} for i in range(10)]
    bar_policy = {"instrument_id": "BTC", "available_at_ms": NOW-10,
                  "max_age_ms": 2000, "recent_bars": 3, "baseline_bars": 5,
                  "shock_ratio_threshold": 2}
    assert analyze_realized_volatility_shock(
        bars, observed_at_ms=NOW, policy=bar_policy)["status"] == "invalid_data"
    bars[0]["evidence_id"] = ""
    assert analyze_realized_volatility_shock(
        bars, observed_at_ms=NOW, policy=bar_policy)["status"] == "invalid_data"

    funding = [
        {"source_id": f"feed-{i}", "venue_id": f"venue-{i}",
         "instrument_id": "ETH-PERP", "funding_time_ms": NOW-100,
         "available_at_ms": NOW-50, "funding_rate": 0.001*i,
         "funding_interval_minutes": 480, "evidence_id": "same-funding-id"}
        for i in range(2)
    ]
    funding_policy = {"instrument_id": "ETH-PERP", "funding_interval_minutes": 480,
                      "available_at_ms": NOW-50, "max_age_ms": 1000,
                      "max_time_skew_ms": 200, "min_venues": 2,
                      "max_abs_dispersion": 0.01}
    assert analyze_funding_dispersion(
        funding, observed_at_ms=NOW, policy=funding_policy)["status"] == "invalid_data"
    funding[0]["evidence_id"] = ""
    assert analyze_funding_dispersion(
        funding, observed_at_ms=NOW, policy=funding_policy)["status"] == "invalid_data"

    depth = [
        {"source_id": f"feed-{i}", "venue_id": f"venue-{i}", "instrument_id": "BTC",
         "snapshot_time_ms": NOW-100, "available_at_ms": NOW-50,
         "bid_depth": 50, "ask_depth": 50, "evidence_id": "same-depth-id"}
        for i in range(2)
    ]
    depth_policy = {"instrument_id": "BTC", "available_at_ms": NOW-50,
                    "max_age_ms": 1000, "max_time_skew_ms": 200,
                    "min_venues": 2, "max_depth_cv": 0.5}
    assert analyze_cross_venue_depth_fragmentation(
        depth, observed_at_ms=NOW, policy=depth_policy)["status"] == "invalid_data"
    depth[0]["evidence_id"] = ""
    assert analyze_cross_venue_depth_fragmentation(
        depth, observed_at_ms=NOW, policy=depth_policy)["status"] == "invalid_data"


def test_lesson48_rejects_availability_before_observation_time():
    l41 = {"status": "available", "observed_at_ms": NOW-100,
           "available_at_ms": NOW-200, "instrument_id": "BTC-PERP",
           "long_liquidation_notional": 100, "short_liquidation_notional": 50}
    l42 = {"status": "available", "observed_at_ms": NOW-100,
           "available_at_ms": NOW-50, "instrument_id": "BTC-PERP",
           "median_open_interest": 10000}
    assert analyze_liquidation_oi_stress(
        l41, l42, observed_at_ms=NOW)["status"] == "invalid_data"


def test_lesson50_rejects_malformed_and_duplicate_provenance_entries():
    results = _all_49()
    results["7"]["evidence_ids"] = ["valid-evidence", ""]
    assert coordinate_lessons_1_to_49(
        results, observed_at_ms=NOW)["audit_ready"] is False

    results = _all_49()
    results["7"]["evidence_ids"] = ["duplicate", "duplicate"]
    assert coordinate_lessons_1_to_49(
        results, observed_at_ms=NOW)["audit_ready"] is False
