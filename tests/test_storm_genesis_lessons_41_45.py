from backend.learning.storm_genesis_lessons_41_45 import (
    analyze_liquidation_pressure, analyze_open_interest_regime,
    analyze_order_book_pressure, analyze_aggressor_flow,
    coordinate_lessons_1_to_44, run_lessons_41_to_45,
)

NOW = 1_800_000_000_000


def test_lesson41_liquidations_are_side_aware_and_event_unique():
    rows = [
        {"source_id": f"s{i}", "venue_id": f"v{i}", "instrument_id": "BTC-PERP",
         "event_time_ms": NOW-100, "available_at_ms": NOW-50,
         "event_id": f"liq-{i}", "liquidated_side": "long",
         "notional": 120.0, "evidence_id": f"e-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id": "BTC-PERP", "candidate_side": "long",
              "available_at_ms": NOW-50, "max_age_ms": 1000,
              "min_sources": 2, "min_venues": 2, "max_adverse_notional": 100}
    out = analyze_liquidation_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["stance"] == "contradicts"
    assert len(out["event_ids"]) == 2
    assert analyze_liquidation_pressure(rows + [rows[0]], observed_at_ms=NOW,
                                        policy=policy)["status"] == "invalid_data"


def test_lesson42_open_interest_reports_regime_without_directional_vote():
    rows = [
        {"source_id": f"s{i}", "instrument_id": "ETH-PERP",
         "snapshot_time_ms": NOW-100, "available_at_ms": NOW-50,
         "previous_open_interest": 100, "open_interest": 112,
         "evidence_id": f"oi-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id": "ETH-PERP", "available_at_ms": NOW-50,
              "max_age_ms": 1000, "min_sources": 2, "min_abs_change_pct": 5}
    out = analyze_open_interest_regime(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["open_interest_regime"] == "expanding"
    assert out["stance"] == "neutral"
    assert out["directional_vote"] is False


def test_lesson43_order_book_imbalance_is_candidate_side_aligned():
    rows = [
        {"source_id": f"s{i}", "instrument_id": "BTC",
         "snapshot_time_ms": NOW-100+i, "available_at_ms": NOW-50,
         "bid_depth": 80, "ask_depth": 20, "evidence_id": f"book-{i}"}
        for i in range(3)
    ]
    policy = {"instrument_id": "BTC", "candidate_side": "long",
              "available_at_ms": NOW-50, "max_age_ms": 1000,
              "min_snapshots": 3, "min_abs_imbalance": 0.2}
    out = analyze_order_book_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["stance"] == "supports"
    policy["candidate_side"] = "short"
    assert analyze_order_book_pressure(rows, observed_at_ms=NOW, policy=policy)["stance"] == "contradicts"


def test_lesson44_aggressor_flow_rejects_duplicate_trade_ids():
    rows = [
        {"source_id": "tape-a", "instrument_id": "SOL", "trade_id": f"t{i}",
         "trade_time_ms": NOW-100, "available_at_ms": NOW-50,
         "aggressor_side": "buy", "notional": 100, "evidence_id": f"trade-{i}"}
        for i in range(3)
    ]
    policy = {"instrument_id": "SOL", "candidate_side": "long",
              "available_at_ms": NOW-50, "max_age_ms": 1000,
              "min_trades": 3, "min_abs_imbalance": 0.2}
    out = analyze_aggressor_flow(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["stance"] == "supports"
    assert analyze_aggressor_flow(rows + [rows[0]], observed_at_ms=NOW,
                                  policy=policy)["status"] == "invalid_data"


def _all_44():
    data = {}
    internal = {20, 25, 30, 35, 40}
    for lesson in range(1, 45):
        item = {"lesson": lesson, "status": "available", "stance": "neutral",
                "observed_at_ms": NOW-100, "available_at_ms": NOW-50,
                "source_id": f"source-{lesson}",
                "source_ids": [f"source-{lesson}"],
                "evidence_ids": [f"evidence-{lesson}"], "event_ids": []}
        if lesson == 40:
            item["vote_ready"] = True
        data[str(lesson)] = item
    return data


def test_lesson45_requires_complete_unique_provenance_and_lesson40_ready():
    out = coordinate_lessons_1_to_44(_all_44(), observed_at_ms=NOW)
    assert out["audit_ready"] is True
    assert out["independent_vote"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["source_id"] == "storm_genesis_lesson_45_coordinator"

    data = _all_44()
    data["3"]["evidence_ids"] = ["evidence-1"]
    blocked = coordinate_lessons_1_to_44(data, observed_at_ms=NOW)
    assert blocked["audit_ready"] is False
    assert blocked["overlap_audit"]["deduplication_required"] is True

    data = _all_44()
    data["40"]["vote_ready"] = False
    blocked = coordinate_lessons_1_to_44(data, observed_at_ms=NOW)
    assert blocked["audit_ready"] is False
    assert "LESSON_40_COORDINATOR_NOT_READY" in blocked["reason_codes"]


def test_runner_never_invents_missing_observations_or_activates_decision():
    out = run_lessons_41_to_45({}, observed_at_ms=NOW)
    assert out["status"] == "shadow_only"
    assert out["lessons"]["41"]["status"] == "invalid_request"
    assert out["lessons"]["45"]["audit_ready"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_full_pipeline_exposes_lessons_41_to_45_as_shadow_only():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    out = run_full_genesis_evidence({"observed_at_ms": NOW})
    assert "41" in out["lesson_41_to_44"]
    assert "44" in out["lesson_41_to_44"]
    assert out["lesson_45_final_audit"]["lesson"] == 45
    assert out["lesson_45_audit_ready"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_lessons_41_and_44_reject_same_event_repeated_by_another_feed():
    liquidation = [
        {"source_id": "feed-a", "venue_id": "venue-a", "instrument_id": "BTC-PERP",
         "event_time_ms": NOW-100, "available_at_ms": NOW-50, "event_id": "same-event",
         "liquidated_side": "long", "notional": 10}
    ]
    liquidation.append(dict(liquidation[0], source_id="feed-b", venue_id="venue-b"))
    liq_policy = {"instrument_id": "BTC-PERP", "candidate_side": "long",
                  "available_at_ms": NOW-50, "max_age_ms": 1000, "min_sources": 2,
                  "min_venues": 2, "max_adverse_notional": 100}
    assert analyze_liquidation_pressure(liquidation, observed_at_ms=NOW,
                                        policy=liq_policy)["status"] == "invalid_data"

    trades = [
        {"source_id": "tape-a", "instrument_id": "BTC", "trade_id": "same-trade",
         "trade_time_ms": NOW-100, "available_at_ms": NOW-50,
         "aggressor_side": "buy", "notional": 10}
    ]
    trades.append(dict(trades[0], source_id="tape-b"))
    trade_policy = {"instrument_id": "BTC", "candidate_side": "long",
                    "available_at_ms": NOW-50, "max_age_ms": 1000,
                    "min_trades": 2, "min_abs_imbalance": 0.1}
    assert analyze_aggressor_flow(trades, observed_at_ms=NOW,
                                  policy=trade_policy)["status"] == "invalid_data"

def test_lesson41_rejects_liquidation_notional_sum_overflow():
    rows = [
        {"source_id":f"s{i}", "venue_id":f"v{i}", "instrument_id":"BTC-PERP",
         "event_time_ms":NOW-100, "available_at_ms":NOW-50,
         "event_id":f"liq-extreme-{i}", "liquidated_side":"long",
         "notional":1e308, "evidence_id":f"liq-extreme-e-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id":"BTC-PERP", "candidate_side":"long",
              "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_sources":2, "min_venues":2, "max_adverse_notional":100}
    out = analyze_liquidation_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson42_rejects_overflowed_open_interest_change():
    rows = [
        {"source_id":f"s{i}", "instrument_id":"ETH-PERP",
         "snapshot_time_ms":NOW-100, "available_at_ms":NOW-50,
         "previous_open_interest":1e-308, "open_interest":1e308,
         "evidence_id":f"oi-extreme-{i}"}
        for i in range(2)
    ]
    policy = {"instrument_id":"ETH-PERP", "available_at_ms":NOW-50,
              "max_age_ms":1000, "min_sources":2, "min_abs_change_pct":5}
    out = analyze_open_interest_regime(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson43_rejects_overflowed_total_order_book_depth():
    rows = [
        {"source_id":f"s{i}", "instrument_id":"BTC",
         "snapshot_time_ms":NOW-100+i, "available_at_ms":NOW-50,
         "bid_depth":1e308, "ask_depth":1e308, "evidence_id":f"book-extreme-{i}"}
        for i in range(3)
    ]
    policy = {"instrument_id":"BTC", "candidate_side":"long",
              "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_snapshots":3, "min_abs_imbalance":0.2}
    out = analyze_order_book_pressure(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None


def test_lesson44_rejects_aggressor_notional_sum_overflow():
    rows = [
        {"source_id":"tape-a", "instrument_id":"SOL", "trade_id":f"extreme-{i}",
         "trade_time_ms":NOW-100, "available_at_ms":NOW-50,
         "aggressor_side":"buy", "notional":1e308, "evidence_id":f"trade-extreme-{i}"}
        for i in range(3)
    ]
    policy = {"instrument_id":"SOL", "candidate_side":"long",
              "available_at_ms":NOW-50, "max_age_ms":1000,
              "min_trades":3, "min_abs_imbalance":0.2}
    out = analyze_aggressor_flow(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["score"] is None



def test_lesson45_rejects_malformed_and_duplicate_identity_lists():
    data = _all_44()
    data["7"]["evidence_ids"] = ["evidence-7", "evidence-7"]
    blocked = coordinate_lessons_1_to_44(data, observed_at_ms=NOW)
    assert blocked["audit_ready"] is False
    assert blocked["identity_invalid_lessons"] == [7]
    assert "LESSON_EVIDENCE_IDENTITY_MALFORMED_OR_DUPLICATED" in blocked["reason_codes"]

    data = _all_44()
    data["8"]["source_ids"] = ["source-8", None]
    blocked = coordinate_lessons_1_to_44(data, observed_at_ms=NOW)
    assert blocked["audit_ready"] is False
    assert blocked["identity_invalid_lessons"] == [8]
