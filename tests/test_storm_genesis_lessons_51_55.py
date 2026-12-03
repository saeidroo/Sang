from backend.learning.storm_genesis_lessons_51_55 import (
    analyze_futures_curve, analyze_spot_volume_concentration,
    analyze_cross_asset_correlation, analyze_scheduled_event_window,
    coordinate_lessons_1_to_54, run_lessons_51_to_55,
)

NOW = 1_800_000_000_000


def test_lesson51_validates_and_measures_dated_futures_curve():
    spot = {"price": 100.0, "source_id": "spot-feed", "evidence_id": "spot-e",
            "observed_at_ms": NOW-100, "available_at_ms": NOW-50}
    rows = [
        {"source_id": "futures-feed", "venue_id": "venue-a", "instrument_id": "BTC",
         "contract_id": f"BTC-{days}", "expiry_time_ms": NOW+days*86_400_000,
         "snapshot_time_ms": NOW-80, "available_at_ms": NOW-40,
         "price": 101.0+days/100, "evidence_id": f"future-{days}"}
        for days in (30, 90)
    ]
    policy = {"instrument_id": "BTC", "spot_reference": spot, "max_age_ms": 1000,
              "max_time_skew_ms": 100, "min_contracts": 2,
              "max_abs_annualized_basis_pct": 25}
    out = analyze_futures_curve(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["contract_count"] == 2
    assert out["forecast_generated"] is False
    assert out["directional_vote"] is False
    rows[0]["expiry_time_ms"] = NOW
    assert analyze_futures_curve(rows, observed_at_ms=NOW, policy=policy)["status"] == "invalid_data"


def test_lesson52_computes_reported_spot_volume_concentration_only():
    rows = [
        {"source_id": f"feed-{i}", "venue_id": f"venue-{i}", "instrument_id": "BTC",
         "window_start_ms": NOW-60000, "window_end_ms": NOW-1000,
         "available_at_ms": NOW-500, "base_volume": volume, "evidence_id": f"volume-{i}"}
        for i, volume in enumerate((80, 10, 10))
    ]
    policy = {"instrument_id": "BTC", "window_start_ms": NOW-60000,
              "window_end_ms": NOW-1000, "max_age_ms": 5000,
              "min_venues": 3, "high_concentration_hhi": 0.5}
    out = analyze_spot_volume_concentration(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert round(out["volume_hhi"], 2) == 0.66
    assert out["concentration_regime"] == "high"
    assert out["wash_trading_detected"] is False
    rows[1]["window_end_ms"] -= 1
    assert analyze_spot_volume_concentration(rows, observed_at_ms=NOW, policy=policy)["status"] == "invalid_data"


def test_lesson53_requires_synchronized_multi_asset_return_series():
    rows = []
    values = {"BTC": [1, 2, 3, 4], "ETH": [2, 4, 6, 8], "SOL": [4, 3, 2, 1]}
    for instrument, series in values.items():
        for index, value in enumerate(series):
            stamp = NOW-4000+index*1000
            rows.append({"instrument_id": instrument, "source_id": f"feed-{instrument}",
                         "close_time_ms": stamp, "available_at_ms": stamp+10,
                         "return_pct": value, "evidence_id": f"{instrument}-{index}"})
    policy = {"interval_ms": 1000, "min_assets": 3, "min_samples": 4,
              "max_age_ms": 2000, "high_average_correlation": 0.7}
    out = analyze_cross_asset_correlation(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["instrument_count"] == 3
    assert out["pair_count"] == 3
    assert out["directional_vote"] is False
    rows[-1]["close_time_ms"] -= 500
    assert analyze_cross_asset_correlation(rows, observed_at_ms=NOW, policy=policy)["status"] == "partial"


def test_lesson54_requires_declared_complete_calendar_coverage():
    events = [{"event_id": "macro-1", "instrument_scope": "ALL",
               "event_time_ms": NOW+60000, "available_at_ms": NOW-100,
               "impact_level": "high", "status": "scheduled",
               "source_ids": ["calendar-a", "calendar-b"], "evidence_id": "event-e"}]
    policy = {"instrument_id": "BTC", "window_before_ms": 60000,
              "window_after_ms": 120000, "coverage_start_ms": NOW-60000,
              "coverage_end_ms": NOW+120000, "available_at_ms": NOW-50,
              "min_coverage_sources": 2, "max_age_ms": 1000,
              "coverage_source_ids": ["calendar-a", "calendar-b"],
              "coverage_complete": True}
    out = analyze_scheduled_event_window(events, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["high_impact_events_in_window"] == 1
    assert out["calendar_completeness_independently_proven"] is False
    policy["coverage_complete"] = False
    assert analyze_scheduled_event_window(events, observed_at_ms=NOW, policy=policy)["status"] == "partial"


def _all_54():
    results = {}
    for lesson in range(1, 55):
        item = {"lesson": lesson, "status": "available", "stance": "neutral",
                "observed_at_ms": NOW-100, "available_at_ms": NOW-50,
                "source_id": f"source-{lesson}", "source_ids": [f"source-{lesson}"],
                "evidence_ids": [f"evidence-{lesson}"], "event_ids": []}
        if lesson == 50:
            item["audit_ready"] = True
        results[str(lesson)] = item
    return results


def test_lesson55_is_non_voting_and_requires_lesson50_and_all_evidence():
    out = coordinate_lessons_1_to_54(_all_54(), observed_at_ms=NOW)
    assert out["audit_ready"] is True
    assert out["required_lessons"] == 54
    assert out["independent_vote"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    results = _all_54()
    results["50"]["audit_ready"] = False
    assert coordinate_lessons_1_to_54(results, observed_at_ms=NOW)["audit_ready"] is False
    results = _all_54()
    results["9"]["evidence_ids"] = ["evidence-2"]
    assert coordinate_lessons_1_to_54(results, observed_at_ms=NOW)["audit_ready"] is False


def test_runner_stays_shadow_only_and_missing_real_inputs_abstain():
    out = run_lessons_51_to_55({}, observed_at_ms=NOW)
    assert out["status"] == "shadow_only"
    assert out["lessons"]["51"]["status"] == "invalid_request"
    assert out["lessons"]["55"]["audit_ready"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_lesson53_rejects_asset_series_with_mismatched_timestamp_coverage():
    rows = []
    for instrument, values in {"BTC": [1, 2, 3, 4], "ETH": [2, 3, 4, 5], "SOL": [3, 4, 5, 6]}.items():
        for index, value in enumerate(values):
            stamp = NOW-4000+index*1000
            if instrument == "SOL" and index == 0:
                continue
            rows.append({"instrument_id": instrument, "source_id": f"feed-{instrument}",
                         "close_time_ms": stamp, "available_at_ms": stamp+10,
                         "return_pct": value, "evidence_id": f"{instrument}-{index}"})
    policy = {"interval_ms": 1000, "min_assets": 3, "min_samples": 3,
              "max_age_ms": 2000, "high_average_correlation": 0.7}
    out = analyze_cross_asset_correlation(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "cross_asset_timestamp_coverage_mismatch"


def test_full_genesis_pipeline_exposes_lessons_51_to_55_without_live_side_effects():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence
    full = run_full_genesis_evidence({"observed_at_ms": NOW})
    assert set(full["lesson_51_to_54"]) == {"51", "52", "53", "54"}
    assert full["lesson_55_final_audit"]["lesson"] == 55
    assert full["lesson_55_audit_ready"] is False
    assert full["genesis_score"] is None
    assert full["verdict"] == "UNKNOWN"
    assert full["real_orders_enabled"] is False
    assert full["affects_radar_membership"] is False

def test_lesson52_rejects_overflowed_reported_volume_total():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC",
         "window_start_ms":NOW-10_000, "window_end_ms":NOW-1_000,
         "available_at_ms":NOW-500, "base_volume":1e308,
         "evidence_id":f"volume-extreme-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id":"BTC", "window_start_ms":NOW-10_000,
              "window_end_ms":NOW-1_000, "max_age_ms":5_000,
              "min_venues":2, "high_concentration_hhi":0.5}
    out = analyze_spot_volume_concentration(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson51_requires_fresh_contract_snapshots_and_unique_evidence_ids():
    spot = {"price": 100.0, "source_id": "spot-feed", "evidence_id": "spot-e",
            "observed_at_ms": NOW-100, "available_at_ms": NOW-50}
    rows = [
        {"source_id": "futures-feed", "venue_id": "venue-a", "instrument_id": "BTC",
         "contract_id": "BTC-30", "expiry_time_ms": NOW+30*86_400_000,
         "snapshot_time_ms": NOW-5000, "available_at_ms": NOW-4990,
         "price": 101.0, "evidence_id": "future-old"},
        {"source_id": "futures-feed", "venue_id": "venue-b", "instrument_id": "BTC",
         "contract_id": "BTC-90", "expiry_time_ms": NOW+90*86_400_000,
         "snapshot_time_ms": NOW-100, "available_at_ms": NOW-90,
         "price": 102.0, "evidence_id": "future-new"},
    ]
    policy = {"instrument_id": "BTC", "spot_reference": spot, "max_age_ms": 1000,
              "max_time_skew_ms": 10000, "min_contracts": 2,
              "max_abs_annualized_basis_pct": 25}
    assert analyze_futures_curve(rows, observed_at_ms=NOW,
                                 policy=policy)["status"] == "partial"

    rows[0]["snapshot_time_ms"] = NOW-100
    rows[0]["available_at_ms"] = NOW-90
    rows[0]["evidence_id"] = "duplicate-evidence"
    rows[1]["evidence_id"] = "duplicate-evidence"
    assert analyze_futures_curve(rows, observed_at_ms=NOW,
                                 policy=policy)["status"] == "invalid_data"


def test_lessons_52_and_54_reject_duplicate_or_malformed_evidence():
    volume = [
        {"source_id": f"feed-{i}", "venue_id": f"venue-{i}", "instrument_id": "BTC",
         "window_start_ms": NOW-60000, "window_end_ms": NOW-1000,
         "available_at_ms": NOW-500, "base_volume": 10,
         "evidence_id": "same-volume-id"}
        for i in range(2)
    ]
    volume_policy = {"instrument_id": "BTC", "window_start_ms": NOW-60000,
                     "window_end_ms": NOW-1000, "max_age_ms": 5000,
                     "min_venues": 2, "high_concentration_hhi": 0.5}
    assert analyze_spot_volume_concentration(
        volume, observed_at_ms=NOW, policy=volume_policy)["status"] == "invalid_data"
    volume[0]["evidence_id"] = ""
    assert analyze_spot_volume_concentration(
        volume, observed_at_ms=NOW, policy=volume_policy)["status"] == "invalid_data"

    events = [{"event_id": f"macro-{i}", "instrument_scope": "ALL",
               "event_time_ms": NOW+60000+i, "available_at_ms": NOW-100,
               "impact_level": "high", "status": "scheduled",
               "source_ids": ["calendar-a", "calendar-b"], "evidence_id": "same-event-e"}
              for i in range(2)]
    event_policy = {"instrument_id": "BTC", "window_before_ms": 60000,
                    "window_after_ms": 120000, "coverage_start_ms": NOW-60000,
                    "coverage_end_ms": NOW+120000, "available_at_ms": NOW-50,
                    "min_coverage_sources": 2, "max_age_ms": 1000,
                    "coverage_source_ids": ["calendar-a", "calendar-b"],
                    "coverage_complete": True}
    assert analyze_scheduled_event_window(
        events, observed_at_ms=NOW, policy=event_policy)["status"] == "invalid_data"
    events[0]["evidence_id"] = ""
    assert analyze_scheduled_event_window(
        events, observed_at_ms=NOW, policy=event_policy)["status"] == "invalid_data"
    events[0]["evidence_id"] = "event-e1"
    events[0]["source_ids"] = ["calendar-a", ""]
    assert analyze_scheduled_event_window(
        events, observed_at_ms=NOW, policy=event_policy)["status"] == "invalid_data"


def test_lesson55_rejects_malformed_and_duplicate_provenance_entries():
    results = _all_54()
    results["9"]["evidence_ids"] = ["valid-evidence", ""]
    assert coordinate_lessons_1_to_54(
        results, observed_at_ms=NOW)["audit_ready"] is False

    results = _all_54()
    results["9"]["source_ids"] = ["duplicate-source", "duplicate-source"]
    assert coordinate_lessons_1_to_54(
        results, observed_at_ms=NOW)["audit_ready"] is False
