import hashlib
import json

from backend.learning.storm_genesis_consensus import aggregate_genesis_evidence, run_full_genesis_evidence

NOW = 1_800_000_000_000


def _lessons():
    lesson_ids = [*range(1, 25), *range(26, 30)]
    return {
        str(i): {
            "result": {
                "lesson": i, "status": "available", "score": None,
                "instrument_id": "BINANCE:SPOT:BTCUSDT",
                **({"evidence_gate": "pass", "instrument_id": "BINANCE:SPOT:BTCUSDT",
                    "quality": {"interval_spacing_verified": True}}
                   if i == 15 else
                   {"validation_gate": "pass", "validation_ready": True,
                    "calibration_activated": False} if i == 24 else
                   {"training_and_market_evidence_separate": True,
                    "daily_bar_count": 2} if i == 26 else {}),
            },
            "stance": "neutral",
            "source_id": f"provider-{i}",
            "observed_at_ms": NOW-1000,
            "available_at_ms": NOW-900,
            "evidence_ids": [f"evidence-{i}"],
            "event_ids": [f"event-{i}"],
        }
        for i in lesson_ids
    }


def _training():
    day = 86_400_000
    day_open = (NOW // day) * day
    first_daily_open = day_open - 2 * day
    last_open = first_daily_open - day
    last_close = first_daily_open - 1
    first_open = first_daily_open - 2 * day
    evidence_ids = [f"consensus-training:{index}" for index in range(10)]
    rules = [
        {"rule_id":"doji","rule_status":"trained_no_material_edge","training_sample_count":5,
         "min_samples":2,"mean_net_return_bps":0.0,"median_net_return_bps":0.0,
         "positive_rate":0.6,"expected_direction":"neutral","all_in_cost_bps":10.0,
         "min_edge_bps":2.0,"max_body_to_range":0.1},
        {"rule_id":"bullish_engulfing","rule_status":"trained","training_sample_count":5,
         "min_samples":2,"mean_net_return_bps":12.0,"median_net_return_bps":12.0,
         "positive_rate":0.6,"expected_direction":"bullish","all_in_cost_bps":10.0,
         "min_edge_bps":2.0},
        {"rule_id":"bearish_engulfing","rule_status":"trained","training_sample_count":5,
         "min_samples":2,"mean_net_return_bps":-8.0,"median_net_return_bps":-8.0,
         "positive_rate":0.6,"expected_direction":"bearish","all_in_cost_bps":10.0,
         "min_edge_bps":2.0},
    ]
    manifest = {
        "instrument_id":"BINANCE:SPOT:BTCUSDT","source_id":"daily-candle-training-v1",
        "training_cutoff_ms":last_close,"training_evidence_ids":evidence_ids,
        "trained_rules":rules,"all_in_cost_bps":10.0,"min_edge_bps":2.0,"min_samples":2,
    }
    fingerprint=hashlib.sha256(
        json.dumps(manifest,sort_keys=True,separators=(",",":")).encode("utf-8")
    ).hexdigest()
    return {
        "status": "available", "source_id": "daily-candle-training-v1",
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "training_cutoff_ms": last_close,
        "available_at_ms": last_close,
        "training_first_open_time_ms": last_open - 9 * day,
        "training_last_open_time_ms": last_open,
        "training_last_close_time_ms": last_close,
        "training_bar_count": 10,
        "training_evidence_ids": evidence_ids,
        "trained_rules": rules,
        "trained_rule_ids": [rule["rule_id"] for rule in rules],
        "all_in_cost_bps":10.0,"min_edge_bps":2.0,"min_samples":2,
        "training_fingerprint_sha256":fingerprint,
    }


def _daily_observations():
    day = 86_400_000
    day_open = (NOW // day) * day
    first_open, second_open = day_open-2*day, day_open-day
    return {
        "status": "available", "source_id": "daily-ohlcv-provider",
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "available_at_ms": NOW-500, "as_of_ms": NOW-500,
        "timezone": "UTC", "interval_ms": day, "max_bar_age_ms": 2*day,
        "fully_closed": True,
        "bars": [
            {"evidence_id": "consensus-daily:1", "open_time_ms": first_open,
             "close_time_ms": first_open+day-1, "available_at_ms": first_open+day+500},
            {"evidence_id": "consensus-daily:2", "open_time_ms": second_open,
             "close_time_ms": second_open+day-1, "available_at_ms": second_open+day+500},
        ],
    }


def _aggregate(lessons=None, training=None, daily=None, **kwargs):
    kwargs.setdefault("candidate_instrument_id", "BINANCE:SPOT:BTCUSDT")
    return aggregate_genesis_evidence(
        lessons if lessons is not None else _lessons(),
        observed_at_ms=NOW,
        previous_day_candle_training=training if training is not None else _training(),
        previous_day_candle_observations=daily if daily is not None else _daily_observations(),
        **kwargs,
    )


def test_consensus_covers_all_24_lessons_and_mandatory_previous_day_candles():
    out = _aggregate(candidate_id="radar-123")
    assert out["status"] == "evidence_assembled_not_decision_ready"
    assert out["version"] == "storm-genesis-consensus-v7"
    assert out["coverage"]["available_lessons"] == 28
    assert out["coverage"]["ratio"] == 1.0
    assert out["previous_day_candle_evidence"]["both_components_usable"] is True
    assert out["data_quality_gate"]["lesson_15_passed"] is True
    assert out["candidate_id"] == "radar-123"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["badge"] == "neutral"



def test_previous_day_training_and_daily_evidence_require_asset_cutoff_and_full_daily_integrity():
    training = _training()
    daily = _daily_observations()
    assert _aggregate(training=training, daily=daily)["previous_day_candle_evidence"]["both_components_usable"]

    wrong_asset = dict(training, instrument_id="BINANCE:SPOT:ETHUSDT")
    rejected = _aggregate(training=wrong_asset, daily=daily)
    assert rejected["previous_day_candle_evidence"]["both_components_usable"] is False

    future_cutoff = dict(training, training_cutoff_ms=daily["as_of_ms"] + 1)
    rejected = _aggregate(training=future_cutoff, daily=daily)
    assert rejected["previous_day_candle_evidence"]["both_components_usable"] is False

    gap = _daily_observations()
    gap["bars"][1]["open_time_ms"] += 86_400_000
    rejected = _aggregate(training=training, daily=gap)
    assert rejected["previous_day_candle_evidence"]["both_components_usable"] is False

    overlapping = _daily_observations()
    reused = dict(training)
    reused["training_evidence_ids"] = ["consensus-daily:1", *training["training_evidence_ids"][1:]]
    manifest = {
        "instrument_id": reused["instrument_id"],
        "source_id": reused["source_id"],
        "training_cutoff_ms": reused["training_cutoff_ms"],
        "training_evidence_ids": reused["training_evidence_ids"],
        "trained_rules": reused["trained_rules"],
        "all_in_cost_bps": reused["all_in_cost_bps"],
        "min_edge_bps": reused["min_edge_bps"],
        "min_samples": reused["min_samples"],
    }
    reused["training_fingerprint_sha256"] = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    rejected = _aggregate(training=reused, daily=overlapping)
    assert rejected["previous_day_candle_evidence"]["both_components_usable"] is False
    assert rejected["previous_day_candle_evidence"]["training_daily_evidence_separated"] is False


def test_consensus_never_activates_score_from_caller_supplied_calibration_flag():
    out = _aggregate(calibration_registry={
        "validated": True, "oos_passed": True, "weights": {"lesson_1": 1}
    })
    assert out["calibration"]["registry_supplied"] is True
    assert out["calibration"]["calibration_activated"] is False
    assert out["decision_readiness"] == "BLOCKED_SCORING_NOT_CALIBRATED"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_consensus_marks_missing_lessons_and_does_not_infer_approval():
    lessons = _lessons()
    del lessons["11"]
    out = _aggregate(lessons=lessons)
    assert out["coverage"]["missing_lessons"] == [11]
    assert "LESSON_COVERAGE_INCOMPLETE" in out["reason_codes"]
    assert out["verdict"] == "UNKNOWN"
    assert out["genesis_score"] is None


def test_consensus_requires_both_daily_training_and_closed_market_observations():
    out = _aggregate(daily={"status": "not_integrated"})
    assert out["previous_day_candle_evidence"]["both_components_usable"] is False
    assert "PREVIOUS_DAY_CANDLE_TRAINING_AND_OBSERVATIONS_REQUIRED" in out["reason_codes"]


def test_consensus_rejects_open_or_future_daily_candles():
    daily = _daily_observations()
    daily["bars"].append({
        "open_time_ms": NOW-1000, "close_time_ms": NOW+1000,
        "available_at_ms": NOW+1000,
    })
    out = _aggregate(daily=daily)
    assert out["previous_day_candle_evidence"]["observations"]["usable"] is False


def test_consensus_requires_lesson_15_quality_gate():
    lessons = _lessons()
    lessons["15"]["result"]["status"] = "partial"
    out = _aggregate(lessons=lessons)
    assert out["data_quality_gate"]["lesson_15_passed"] is False
    assert "LESSON_15_DATA_QUALITY_GATE_NOT_PASSED" in out["reason_codes"]


def test_consensus_blocks_lesson15_without_declared_source_identity():
    lessons = _lessons()
    lessons["15"]["source_id"] = None
    lessons["15"]["result"]["source_id"] = None
    out = _aggregate(lessons=lessons)
    assert out["data_quality_gate"]["source_identity_present"] is False
    assert out["data_quality_gate"]["lesson_15_passed"] is False
    assert "LESSON_15_DATA_QUALITY_GATE_NOT_PASSED" in out["reason_codes"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_consensus_blocks_lesson15_without_instrument_identity():
    lessons = _lessons()
    lessons["15"]["result"].pop("instrument_id", None)
    out = _aggregate(lessons=lessons)
    assert out["data_quality_gate"]["source_identity_present"] is False
    assert out["data_quality_gate"]["lesson_15_passed"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_consensus_detects_cross_lesson_event_overlap_to_prevent_double_count():
    lessons = _lessons()
    lessons["2"]["event_ids"] = ["same-candle-event"]
    lessons["6"]["event_ids"] = ["same-candle-event"]
    out = _aggregate(lessons=lessons)
    overlap = out["cross_lesson_overlap"]["event_overlaps"]
    assert overlap == [{"event_id": "same-candle-event", "lesson_ids": [2, 6]}]
    assert out["cross_lesson_overlap"]["deduplication_required"] is True
    assert "CROSS_LESSON_EVIDENCE_OVERLAP_DEDUPLICATION_REQUIRED" in out["reason_codes"]


def test_consensus_detects_conflicting_stances_inside_same_evidence_domain():
    lessons = _lessons()
    lessons["2"]["stance"] = "supports"
    lessons["5"]["stance"] = "contradicts"
    out = _aggregate(lessons=lessons)
    assert out["conflicts"]["domains_with_internal_conflict"] == ["price_action"]
    assert "WITHIN_DOMAIN_EVIDENCE_CONFLICT" in out["reason_codes"]
    assert out["verdict"] == "UNKNOWN"


def test_consensus_requires_source_identity_before_counting_lesson_evidence():
    lessons = _lessons()
    lessons["1"]["stance"] = "supports"
    lessons["1"].pop("source_id")
    lessons["1"].pop("source_ids", None)
    out = _aggregate(lessons=lessons)
    lesson = out["lesson_statuses"]["1"]
    assert lesson["source_identity_valid"] is False
    assert lesson["time_metadata_valid"] is True
    assert lesson["time_valid"] is False
    assert 1 in out["coverage"]["source_unverified_lessons"]
    assert "LESSON_SOURCE_IDENTITY_UNVERIFIED" in out["reason_codes"]
    assert "LESSON_EVIDENCE_TIME_OR_AVAILABILITY_UNVERIFIED" not in out["reason_codes"]
    assert 1 not in out["domains"]["microstructure"]["stance_summary"]["supports"]


def test_consensus_rejects_future_lesson_availability_metadata():
    lessons = _lessons()
    lessons["8"]["available_at_ms"] = NOW+1
    out = _aggregate(lessons=lessons)
    assert out["coverage"]["time_unverified_lessons"] == [8]
    assert "LESSON_EVIDENCE_TIME_OR_AVAILABILITY_UNVERIFIED" in out["reason_codes"]


def test_consensus_keeps_every_radar_mutation_flag_false():
    out = _aggregate()
    assert out["affects_radar_membership"] is False
    assert out["affects_radar_order"] is False
    assert out["affects_radar_rank"] is False
    assert out["real_orders_enabled"] is False


def test_full_pipeline_runs_all_24_lessons_and_lesson25_vote_stays_unknown():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "candidate_id": "radar-candidate-1",
        "foundation_payload": {},
        "context_payload": {},
        "advanced_payload": {},
    })
    assert out["status"] == "shadow_only"
    assert out["mode"] == "SHADOW_ONLY"
    assert out["lesson_25_final_coordination"] == out["consensus"]
    assert out["lesson_20_final_coordination"] == out["consensus"]
    checkpoint = out["lesson_20_coordination_checkpoint"]
    assert checkpoint["independent_vote"] is False
    assert checkpoint["score"] is None
    assert checkpoint["stance"] == "unknown"
    assert checkpoint["upstream_lesson_statuses"]["16"] == "not_evaluated"
    assert checkpoint["upstream_lesson_statuses"]["17"] == "not_evaluated"
    assert checkpoint["upstream_lesson_statuses"]["18"] == "not_evaluated"
    assert checkpoint["upstream_lesson_statuses"]["19"] == "not_evaluated"
    for lesson_id in range(16, 20):
        lesson = out["lesson_16_to_19"]["lessons"][str(lesson_id)]
        assert lesson["status"] == "not_evaluated"
        assert lesson["reason"] == "source_payload_not_supplied"
    assert set(out["consensus"]["lesson_statuses"]) == {
        *(str(i) for i in range(1, 25)), *(str(i) for i in range(26, 30))
    }
    assert out["lesson_30_final_integration_audit"]["lesson"] == 30
    assert out["lesson_30_final_integration_audit"]["independent_vote"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["badge"] == "neutral"
    assert out["affects_radar_membership"] is False
    assert out["affects_radar_order"] is False
    assert out["affects_radar_rank"] is False
    assert out["real_orders_enabled"] is False


def test_full_pipeline_bridges_v23_news_feed_without_overstating_article_lifecycle():
    observed = NOW
    feed_observed = observed - 500
    feed_available = observed - 400
    snapshot_at = observed - 200
    news_alert = {
        "asset": "BTC",
        "block_trading": False,
        "alert_text": None,
        "sentiment": {"label": "neutral", "score": 0.0, "source": "not_available"},
        "fear_greed": {"value": 42, "classification": "Fear"},
        "genesis_news_feed": {
            "schema_version": "storm-genesis-news-feed-v1",
            "symbol": "BTCUSDT",
            "snapshot_at_ms": snapshot_at,
            "available_at_ms": observed - 100,
            "coverage_complete": True,
            "rss_sentiment_inferred": False,
            "asset_alias_registry": {"BTCUSDT": ["BTC", "Bitcoin"]},
            "feeds": {
                feed_id: {
                    "source_id": feed_id,
                    "source_group": source_group,
                    "status": "fresh",
                    "cache_state": "fresh",
                    "provider_fetch_success": True,
                    "stale_fallback": False,
                    "observed_at_ms": feed_observed,
                    "available_at_ms": feed_available,
                }
                for feed_id, source_group in (
                    ("coindesk_rss", "coindesk"),
                    ("cointelegraph_rss", "cointelegraph"),
                    ("macro_calendar", "forex_factory"),
                )
            },
            "articles": [{
                "article_id": "news-article:btc-update-1",
                "event_id": "news-article:btc-update-1",
                "source": "CoinDesk",
                "source_id": "coindesk_rss",
                "source_group": "coindesk",
                "url": "https://www.coindesk.com/markets/bitcoin-update",
                "title": "Bitcoin market update",
                "published_at_ms": observed - 1_000,
                "observed_at_ms": feed_observed,
                "available_at_ms": feed_available,
                "evidence_id": "news-evidence:btc-update-1",
            }],
            "macro_events": [],
        },
    }

    out = run_full_genesis_evidence({
        "observed_at_ms": observed,
        "candidate_id": "BTCUSDT",
        "news_alert": news_alert,
    })

    l56 = out["lesson_56_to_59"]["56"]
    l57 = out["lesson_56_to_59"]["57"]
    l61_to_63 = out["lesson_61_to_63"]
    l64 = out["lesson_64_news_bridge"]

    assert l56["status"] == "available"
    assert l56["accepted_count"] == 1
    assert l57["status"] == "available"
    assert l57["mappings"][0]["asset_id"] == "BTCUSDT"
    assert l61_to_63["61"]["status"] == "available"
    # V23.0.334 RSS records do not carry correction/retraction lineage.
    assert l61_to_63["62"]["status"] == "partial"
    assert l61_to_63["62"]["correction_metadata_supported"] is False
    assert l61_to_63["63"]["no_lookahead_verified"] is True
    assert l64["status"] == "partial"
    assert l64["news_packet_ready"] is False
    assert l64["full_curriculum_ready"] is False
    assert l64["bridge_ready"] is False
    assert l64["rss_sentiment_inferred"] is False
    assert l64["news_packet"]["rss_sentiment"] == "NOT_INFERRED"
    assert l64["news_packet"]["existing_news_block_trading"] is False
    assert l64["news_packet"]["trade_authorization"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["mode"] == "SHADOW_ONLY"
    assert out["real_orders_enabled"] is False


def test_consensus_does_not_pass_lesson15_on_status_alone():
    lessons = _lessons()
    lessons["15"]["result"] = {"lesson": 15, "status": "available", "score": None}
    out = _aggregate(lessons=lessons)
    assert out["data_quality_gate"]["lesson_15_passed"] is False
    assert out["data_quality_gate"]["evidence_gate_passed"] is False
    assert out["data_quality_gate"]["interval_spacing_verified"] is False
    assert "LESSON_15_DATA_QUALITY_GATE_NOT_PASSED" in out["reason_codes"]


def test_consensus_rejects_daily_candle_available_before_its_close():
    daily = _daily_observations()
    daily["bars"][0]["available_at_ms"] = daily["bars"][0]["close_time_ms"]-1
    out = _aggregate(daily=daily)
    assert out["previous_day_candle_evidence"]["observations"]["usable"] is False
    assert "PREVIOUS_DAY_CANDLE_TRAINING_AND_OBSERVATIONS_REQUIRED" in out["reason_codes"]


def test_invalid_lesson_stance_cannot_create_a_false_domain_conflict():
    lessons = _lessons()
    lessons["2"]["result"]["status"] = "invalid_data"
    lessons["2"]["stance"] = "supports"
    lessons["5"]["stance"] = "contradicts"
    out = _aggregate(lessons=lessons)
    assert "price_action" not in out["conflicts"]["domains_with_internal_conflict"]
    assert 2 in out["coverage"]["partial_lessons"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_consensus_requires_lesson24_walk_forward_validation_gate():
    lessons = _lessons()
    lessons["24"]["result"]["validation_gate"] = "blocked"
    lessons["24"]["result"]["validation_ready"] = False
    out = _aggregate(lessons=lessons)
    assert out["walk_forward_validation_gate"]["lesson_24_passed"] is False
    assert "WALK_FORWARD_OUTCOME_VALIDATION_NOT_PASSED" in out["reason_codes"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_lesson20_checkpoint_has_no_independent_vote_in_domain_aggregation():
    lessons = _lessons()
    lessons["20"]["stance"] = "supports"
    out = _aggregate(lessons=lessons)
    assert out["domains"]["coordination_checkpoint"]["stance_summary"]["supports"] == []
    assert out["domains"]["coordination_checkpoint"]["stance_summary"]["unknown"] == []
    assert out["domains"]["coordination_checkpoint"]["stance_summary"]["neutral"] == []
    assert out["domains"]["coordination_checkpoint"]["conflict"] is False


def test_full_runner_exposes_lessons_31_to_35_without_enabling_decisions():
    out = run_full_genesis_evidence({"observed_at_ms": NOW})
    assert "31" in out["lesson_31_to_34"]
    assert "32" in out["lesson_31_to_34"]
    assert "33" in out["lesson_31_to_34"]
    assert "34" in out["lesson_31_to_34"]
    assert out["lesson_35_final_consensus"]["lesson"] == 35
    assert out["lesson_35_vote_ready"] is False
    assert out["lesson_35_consensus_vote"] == "ABSTAIN"
    assert set(out["lesson_36_to_39"]) == {"36", "37", "38", "39"}
    assert out["lesson_40_final_consensus"]["lesson"] == 40
    lesson40 = out["lesson_40_final_consensus"]
    assert out["lesson_40_vote_ready"] is False
    # Missing real feeds for lessons 36-39 must remain partial, never ready.
    assert set(out["lesson_36_to_39"]) == {"36", "37", "38", "39"}
    assert all(out["lesson_36_to_39"][str(i)]["status"] == "invalid_request"
               for i in range(36, 40))
    assert lesson40["status"] == "partial"
    assert lesson40["available_at_ms"] == NOW
    assert lesson40["lesson_35_coordinator_ready"] is False
    assert lesson40["vote_ready"] is False
    assert lesson40["consensus_vote"] == "ABSTAIN"
    assert out["lesson_40_consensus_vote"] == "ABSTAIN"
    assert lesson40["genesis_score"] is None
    assert lesson40["verdict"] == "UNKNOWN"
    assert lesson40["real_orders_enabled"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["mode"] == "SHADOW_ONLY"

def test_consensus_rejects_wrapper_result_status_and_timestamp_conflicts():
    lessons = _lessons()
    lessons["1"] = {
        "result": {"status": "available", "stance": "supports",
                   "observed_at_ms": NOW-1000, "available_at_ms": NOW-900,
                   "evidence_ids": ["nested-evidence-1"]},
        "status": "partial", "stance": "supports",
        "observed_at_ms": NOW-1000, "available_at_ms": NOW-900,
    }
    out = _aggregate(lessons=lessons)
    assert 1 in out["coverage"]["partial_lessons"]
    assert out["lesson_statuses"]["1"]["status"] == "invalid_data"
    assert out["verdict"] == "UNKNOWN"

    lessons = _lessons()
    lessons["1"]["result"]["observed_at_ms"] = NOW-1000
    lessons["1"]["result"]["available_at_ms"] = NOW-900
    lessons["1"]["observed_at_ms"] = NOW-800
    out = _aggregate(lessons=lessons)
    assert 1 in out["coverage"]["time_unverified_lessons"]
    assert out["lesson_statuses"]["1"]["time_valid"] is False


def test_consensus_rejects_wrapper_result_stance_conflicts():
    lessons = _lessons()
    lessons["1"] = {
        "result": {"status": "available", "stance": "contradicts",
                   "observed_at_ms": NOW-1000, "available_at_ms": NOW-900,
                   "evidence_ids": ["evidence-1"]},
        "status": "available", "stance": "supports",
        "observed_at_ms": NOW-1000, "available_at_ms": NOW-900,
    }
    out = _aggregate(lessons=lessons)
    assert out["lesson_statuses"]["1"]["status"] == "invalid_data"
    assert 1 in out["coverage"]["partial_lessons"]
    assert "INVALID_LESSON_STATUS_OR_STANCE" in out["reason_codes"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_consensus_unions_wrapper_and_nested_evidence_identifiers():
    lessons = _lessons()
    lessons["1"] = {
        "result": {"status": "available", "stance": "neutral",
                   "observed_at_ms": NOW-1000, "available_at_ms": NOW-900,
                   "evidence_ids": ["shared-evidence"]},
        "status": "available", "stance": "neutral",
        "observed_at_ms": NOW-1000, "available_at_ms": NOW-900,
        "evidence_ids": [],
    }
    lessons["2"]["evidence_ids"] = ["shared-evidence"]
    out = _aggregate(lessons=lessons)
    assert out["cross_lesson_overlap"]["deduplication_required"] is True
    assert {"evidence_id": "shared-evidence", "lesson_ids": [1, 2]} in out["cross_lesson_overlap"]["evidence_overlaps"]

def test_full_pipeline_preserves_candidate_instrument_id_without_inference():
    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "candidate_id": "manual-analysis-request-1",
        "candidate_instrument_id": "BINANCE:SPOT:BTCUSDT",
    })
    assert out["consensus"]["candidate_id"] == "manual-analysis-request-1"
    assert out["consensus"]["candidate_instrument_id"] == "BINANCE:SPOT:BTCUSDT"
    assert out["consensus"]["candidate_instrument_binding"]["candidate_instrument_id"] == (
        "BINANCE:SPOT:BTCUSDT"
    )
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_full_pipeline_preserves_caller_supplied_provenance_into_lesson40():
    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "lesson_evidence_metadata": {
            "1": {
                "source_id": "exchange-primary",
                "source_ids": ["exchange-secondary"],
                "observed_at_ms": NOW-100,
                "available_at_ms": NOW-50,
                "evidence_ids": ["pipeline-evidence-1"],
                "event_ids": ["pipeline-event-1"],
            }
        },
    })
    provenance = out["lesson_40_final_consensus"]["provenance_by_lesson"]
    assert set(provenance) == {str(i) for i in range(1, 40)}
    assert set(range(2, 15)).issubset(
        out["lesson_40_final_consensus"]["lessons_without_source_identity"]
    )
    assert 1 not in out["lesson_40_final_consensus"]["lessons_without_source_identity"]
    assert provenance["1"]["source_ids"] == ["exchange-primary", "exchange-secondary"]
    assert provenance["1"]["observed_at_ms"] == NOW-100
    assert provenance["1"]["available_at_ms"] == NOW-50
    assert provenance["1"]["evidence_ids"] == ["pipeline-evidence-1"]
    assert provenance["1"]["event_ids"] == ["pipeline-event-1"]
    assert "storm_genesis_lesson_35_coordinator" in provenance["35"]["source_ids"]
    assert out["lesson_40_vote_ready"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"

def test_consensus_preserves_nested_source_id_when_wrapper_source_id_is_null():
    lessons = _lessons()
    lessons["1"] = {
        "result": {
            "status": "available", "stance": "neutral",
            "observed_at_ms": NOW-1000, "available_at_ms": NOW-900,
            "source_id": "nested-provider",
        },
        "status": "available", "stance": "neutral",
        "observed_at_ms": NOW-1000, "available_at_ms": NOW-900,
        "source_id": None,
    }
    out = _aggregate(lessons=lessons)
    assert out["lesson_statuses"]["1"]["source_id"] == "nested-provider"
    assert out["lesson_statuses"]["1"]["source_ids"] == ["nested-provider"]

def test_consensus_falls_back_to_nested_timestamps_when_wrapper_values_are_null():
    lessons = _lessons()
    lessons["1"] = {
        "result": {
            "status": "available", "stance": "neutral",
            "observed_at_ms": NOW-1000, "available_at_ms": NOW-900,
            "source_id": "nested-provider",
        },
        "status": "available", "stance": "neutral",
        "observed_at_ms": None, "available_at_ms": None,
        "source_id": None,
    }
    out = _aggregate(lessons=lessons)
    assert out["lesson_statuses"]["1"]["time_valid"] is True
    assert out["lesson_statuses"]["1"]["observed_at_ms"] == NOW-1000
    assert out["lesson_statuses"]["1"]["available_at_ms"] == NOW-900
    assert out["lesson_statuses"]["1"]["source_id"] == "nested-provider"

def test_full_pipeline_exposes_missing_evidence_identity_and_internal_coordinator_evidence():
    out = run_full_genesis_evidence({"observed_at_ms": NOW})
    lesson40 = out["lesson_40_final_consensus"]
    assert set(range(1, 15)).issubset(lesson40["lessons_without_evidence_identity"])
    assert lesson40["provenance_by_lesson"]["35"]["evidence_ids"] == ["lesson35:aggregate"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"

def test_full_runner_preserves_missing_availability_for_successful_upstream_lesson(monkeypatch):
    from backend.learning import storm_genesis_lessons_31_35 as lesson_module

    original_runner = lesson_module.run_lessons_31_to_35

    def runner_with_missing_source_availability(payload, *, observed_at_ms):
        output = original_runner(payload, observed_at_ms=observed_at_ms)
        output["lessons"]["31"] = {
            "lesson": 31, "status": "available", "stance": "supports",
            "source_id": "test-provider", "source_ids": ["test-provider"],
            "observed_at_ms": observed_at_ms - 100,
            "available_at_ms": None,
            "evidence_ids": ["lesson31:missing-availability"],
            "event_ids": [],
        }
        return output

    monkeypatch.setattr(
        lesson_module, "run_lessons_31_to_35",
        runner_with_missing_source_availability,
    )
    output = run_full_genesis_evidence({"observed_at_ms": NOW})
    lesson40 = output["lesson_40_final_consensus"]
    lesson31_provenance = lesson40["provenance_by_lesson"]["31"]

    assert lesson31_provenance["available_at_ms"] is None
    assert lesson40["vote_ready"] is False
    assert lesson40["consensus_vote"] == "ABSTAIN"
    assert 31 in lesson40["time_invalid_lessons"]



def test_invalid_lesson_is_excluded_from_domain_neutral_and_unknown_summaries():
    lessons = _lessons()
    lessons["1"]["status"] = "invalid_data"
    lessons["1"]["result"]["status"] = "invalid_data"
    lessons["1"]["stance"] = "neutral"
    lessons["1"]["result"]["stance"] = "neutral"
    out = _aggregate(lessons=lessons)
    domain = out["domains"]["microstructure"]
    assert 1 in domain["excluded_lessons"]
    assert 1 not in domain["available_lessons"]
    assert 1 not in domain["stance_summary"]["neutral"]
    assert 1 not in domain["stance_summary"]["unknown"]


def test_partial_lesson_3_is_excluded_from_lesson25_risk_domain_coverage():
    lessons = _lessons()
    lessons["3"]["result"]["status"] = "partial"

    out = _aggregate(lessons=lessons)

    assert 3 in out["coverage"]["partial_lessons"]
    assert 3 not in out["domains"]["risk"]["available_lessons"]
    assert 3 in out["domains"]["risk"]["partial_lessons"]
    assert out["coverage"]["available_lessons"] == 27
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_partial_lesson_3_is_excluded_without_blocking_remaining_lesson30_gate(monkeypatch):
    import backend.learning.storm_genesis_market_dynamics as market_dynamics

    monkeypatch.setattr(
        market_dynamics, "evaluate_previous_day_candle_learning",
        lambda *_args, **_kwargs: {"status": "available"},
    )
    lessons = _lessons()
    lessons["3"]["result"]["status"] = "partial"
    lessons["25"] = {
        "result": {"lesson": 25, "status": "available"},
        "status": "available",
    }

    out = market_dynamics.coordinate_lessons_1_to_29(
        lessons,
        observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily_observations(),
    )

    assert out["status"] == "partial"
    assert 3 in out["unavailable_lessons"]
    assert out["integration_gate"] == "pass"
    assert 3 in out["excluded_lessons"]
    assert 3 not in out["eligible_lessons"]
    assert "LESSON_EVIDENCE_NOT_COMPLETE" in out["reason_codes"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_partial_lesson_3_stays_blocked_through_full_genesis_coordinators():
    minute_ms = 60_000
    closes = [1e-200, 1.0, 1e200]
    bars = [
        {
            "open_time_ms": NOW - (3 - index) * minute_ms,
            "close_time_ms": NOW - (2 - index) * minute_ms,
            "open": close, "high": close, "low": close, "close": close,
            "volume": 1.0,
        }
        for index, close in enumerate(closes)
    ]

    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "foundation_payload": {
            "bars": bars, "interval_ms": minute_ms, "minimum_returns": 2,
        },
    })

    assert out["lesson_1_to_5"]["lesson_3_returns_risk"]["status"] == "partial"
    assert out["consensus"]["lesson_statuses"]["3"]["status"] == "partial"
    assert 3 in out["consensus"]["coverage"]["partial_lessons"]
    assert out["lesson_30_final_integration_audit"]["lesson_statuses"]["3"] == "partial"
    assert 3 in out["lesson_30_final_integration_audit"]["unavailable_lessons"]
    assert out["lesson_30_integration_gate"] == "blocked"
    assert 3 in out["lesson_35_final_consensus"]["partial_lessons"]
    assert out["lesson_35_vote_ready"] is False
    assert out["lesson_35_consensus_vote"] == "ABSTAIN"
    assert 3 in out["lesson_40_final_consensus"]["partial_lessons"]
    assert out["lesson_40_vote_ready"] is False
    assert out["lesson_40_consensus_vote"] == "ABSTAIN"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_invalid_data_lesson_3_is_blocked_through_all_genesis_coordinators():
    minute_ms = 60_000
    starts = [NOW - 4 * minute_ms, NOW - 3 * minute_ms, NOW - minute_ms]
    closes = [100.0, 101.0, 102.0]
    bars = []
    for start, close in zip(starts, closes):
        bars.append({
            "open_time_ms": start,
            "close_time_ms": start + minute_ms,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": 1.0,
        })

    output = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "foundation_payload": {
            "bars": bars,
            "interval_ms": minute_ms,
            "minimum_returns": 2,
        },
    })

    lesson3 = output["lesson_1_to_5"]["lesson_3_returns_risk"]
    assert lesson3["status"] == "invalid_data"
    assert lesson3["reason"] == "timestamps_must_match_expected_interval"
    assert output["consensus"]["lesson_statuses"]["3"]["status"] == "invalid_data"
    assert 3 in output["consensus"]["coverage"]["partial_lessons"]
    assert 3 not in output["consensus"]["domains"]["risk"]["available_lessons"]

    lesson30 = output["lesson_30_final_integration_audit"]
    assert lesson30["lesson_statuses"]["3"] == "invalid_data"
    assert 3 in lesson30["unavailable_lessons"]
    assert output["lesson_30_integration_gate"] == "blocked"

    lesson35 = output["lesson_35_final_consensus"]
    lesson40 = output["lesson_40_final_consensus"]
    assert 3 in lesson35["partial_lessons"]
    assert lesson35["vote_ready"] is False
    assert lesson35["consensus_vote"] == "ABSTAIN"
    assert 3 in lesson40["partial_lessons"]
    assert lesson40["vote_ready"] is False
    assert lesson40["consensus_vote"] == "ABSTAIN"
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
    assert output["real_orders_enabled"] is False


def test_precision_limited_long_loss_in_lesson_3_stays_blocked_full_genesis():
    minute_ms = 60_000
    candle_count = 4001
    first_open_time = NOW - candle_count * minute_ms
    bars = []
    for index in range(candle_count):
        close = 0.99 ** index
        open_time = first_open_time + index * minute_ms
        bars.append({
            "open_time_ms": open_time,
            "close_time_ms": open_time + minute_ms,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": 1.0,
        })

    output = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "foundation_payload": {
            "bars": bars,
            "interval_ms": minute_ms,
            "minimum_returns": 100,
        },
    })

    risk = output["lesson_1_to_5"]["lesson_3_returns_risk"]
    assert risk["status"] == "partial"
    assert "cumulative_return_rounds_to_total_loss" in risk["numeric_warnings"]
    assert "max_drawdown_rounds_to_full_loss" in risk["numeric_warnings"]
    assert output["consensus"]["lesson_statuses"]["3"]["status"] == "partial"
    assert 3 in output["consensus"]["coverage"]["partial_lessons"]
    assert 3 not in output["consensus"]["domains"]["risk"]["available_lessons"]
    assert output["lesson_30_integration_gate"] == "blocked"
    assert output["lesson_35_vote_ready"] is False
    assert output["lesson_35_consensus_vote"] == "ABSTAIN"
    assert output["lesson_40_vote_ready"] is False
    assert output["lesson_40_consensus_vote"] == "ABSTAIN"
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
    assert output["real_orders_enabled"] is False



def test_partial_lesson_4_volume_quality_is_excluded_and_blocks_genesis_consensus():
    minute_ms = 60_000
    candle_count = 22
    first_open = NOW - candle_count * minute_ms
    bars = []
    for index in range(candle_count):
        price = 100.0 + index * 0.25
        open_time = first_open + index * minute_ms
        bars.append({
            "open_time_ms": open_time,
            "close_time_ms": open_time + minute_ms,
            "open": price,
            "high": price,
            "low": price,
            "close": price,
            "volume": 0.0,
            "quote_volume": 0.0,
        })

    output = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "foundation_payload": {
            "bars": bars,
            "interval_ms": minute_ms,
            "minimum_returns": 2,
            "volume_baseline_window": 20,
        },
    })

    lesson4 = output["lesson_1_to_5"]["lesson_4_volume_quality"]
    assert lesson4["status"] == "partial"
    assert lesson4["relative_volume"] is None
    assert lesson4["relative_quote_volume"] is None
    assert "relative_volume" in lesson4["required_metric_missing"]
    assert "volume_change" in lesson4["required_metric_missing"]
    assert lesson4["quote_component_status"] == "partial"

    consensus = output["consensus"]
    assert consensus["lesson_statuses"]["4"]["status"] == "partial"
    assert 4 in consensus["coverage"]["partial_lessons"]
    assert 4 not in consensus["domains"]["volume_liquidity"]["available_lessons"]
    assert 4 in consensus["domains"]["volume_liquidity"]["partial_lessons"]

    lesson30 = output["lesson_30_final_integration_audit"]
    assert lesson30["lesson_statuses"]["4"] == "partial"
    assert 4 in lesson30["unavailable_lessons"]
    assert output["lesson_30_integration_gate"] == "blocked"

    lesson35 = output["lesson_35_final_consensus"]
    lesson40 = output["lesson_40_final_consensus"]
    assert 4 in lesson35["partial_lessons"]
    assert lesson35["vote_ready"] is False
    assert lesson35["consensus_vote"] == "ABSTAIN"
    assert 4 in lesson40["partial_lessons"]
    assert lesson40["vote_ready"] is False
    assert lesson40["consensus_vote"] == "ABSTAIN"
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
    assert output["real_orders_enabled"] is False


def test_consensus_rejects_conflicting_wrapper_and_result_source_ids():
    lessons = _lessons()
    lessons["1"]["source_id"] = "wrapper-provider"
    lessons["1"]["result"]["source_id"] = "result-provider"
    out = _aggregate(lessons=lessons)
    lesson = out["lesson_statuses"]["1"]
    assert lesson["status"] == "invalid_data"
    assert lesson["source_identity_valid"] is False
    assert lesson["time_metadata_valid"] is False
    assert lesson["time_valid"] is False
    assert 1 not in out["domains"]["microstructure"]["stance_summary"]["supports"]
    assert "INVALID_LESSON_STATUS_OR_STANCE" in out["reason_codes"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_missing_lessons_are_not_misreported_as_malformed_identifiers():
    out = _aggregate(lessons={})
    assert out["coverage"]["missing_lessons"]
    assert out["coverage"]["identifier_invalid_lessons"] == []
    assert out["coverage"]["all_lessons_present"] is False


def test_lesson25_requires_exact_candidate_instrument_binding_for_each_score():
    lessons = _lessons()
    lessons["1"]["result"]["score"] = 8
    lessons["2"]["result"]["score"] = 6
    lessons["2"]["result"]["instrument_id"] = "BINANCE:SPOT:ETHUSDT"
    out = _aggregate(
        lessons=lessons,
        candidate_instrument_id="BINANCE:SPOT:BTCUSDT",
    )
    aggregate = out["lesson_score_aggregation"]
    assert aggregate["score_1_to_10"] == 8.0
    assert aggregate["eligible_lesson_ids"] == [1]
    assert aggregate["excluded_lessons"]["2"] == "LESSON_INSTRUMENT_MISMATCH"
    assert out["candidate_instrument_binding"]["status"] == "conflict"
    assert out["candidate_instrument_binding"]["mismatched_lesson_ids"] == [2]


def test_lesson25_does_not_produce_asset_score_without_candidate_instrument_id():
    lessons = _lessons()
    lessons["1"]["result"]["score"] = 8
    out = _aggregate(lessons=lessons, candidate_instrument_id=None)
    assert out["lesson_score_aggregation"]["score_1_to_10"] is None
    assert out["lesson_score_aggregation"]["excluded_lessons"]["1"] == (
        "CANDIDATE_INSTRUMENT_ID_REQUIRED"
    )
    assert out["candidate_instrument_binding"]["status"] == "candidate_instrument_missing"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_lesson25_excludes_all_scored_lessons_sharing_cross_lesson_evidence():
    lessons = _lessons()
    lessons["1"]["result"]["score"] = 8
    lessons["2"]["result"]["score"] = 6
    lessons["1"]["evidence_ids"] = ["shared-candle"]
    lessons["2"]["evidence_ids"] = ["shared-candle"]
    out = _aggregate(lessons=lessons)
    aggregate = out["lesson_score_aggregation"]
    assert aggregate["score_1_to_10"] is None
    assert aggregate["eligible_lesson_ids"] == []
    assert aggregate["excluded_lessons"]["1"] == "CROSS_LESSON_EVIDENCE_OVERLAP"
    assert aggregate["excluded_lessons"]["2"] == "CROSS_LESSON_EVIDENCE_OVERLAP"
    assert out["score_exclusion_audit"]["cross_lesson_overlap_excluded_lesson_ids"] == [1, 2]


def test_lesson25_excludes_scored_lessons_in_conflicting_directional_domain():
    lessons = _lessons()
    lessons["3"]["result"]["score"] = 8
    lessons["6"]["result"]["score"] = 6
    lessons["3"]["stance"] = "supports"
    lessons["6"]["stance"] = "contradicts"
    out = _aggregate(lessons=lessons)
    aggregate = out["lesson_score_aggregation"]
    assert aggregate["score_1_to_10"] is None
    assert aggregate["excluded_lessons"]["3"] == "WITHIN_DOMAIN_STANCE_CONFLICT"
    assert aggregate["excluded_lessons"]["6"] == "WITHIN_DOMAIN_STANCE_CONFLICT"
    assert out["score_exclusion_audit"]["within_domain_conflict_excluded_lesson_ids"] == [3, 6]


def test_lesson25_rejects_duplicate_or_malformed_evidence_identifiers():
    lessons = _lessons()
    lessons["1"]["result"]["score"] = 8
    lessons["1"]["evidence_ids"] = ["duplicate-id", "duplicate-id"]
    out = _aggregate(lessons=lessons)
    assert out["lesson_statuses"]["1"]["status"] == "invalid_data"
    assert out["lesson_statuses"]["1"]["identifier_metadata_valid"] is False
    assert 1 in out["coverage"]["identifier_invalid_lessons"]
    assert out["lesson_score_aggregation"]["eligible_lesson_ids"] == []
    assert out["genesis_score"] is None


def test_lesson25_rejects_malformed_source_id_list_even_if_scalar_source_exists():
    lessons = _lessons()
    lessons["1"]["source_ids"] = ["provider-1", 17]
    lessons["1"]["result"]["score"] = 8
    out = _aggregate(lessons=lessons)
    assert out["lesson_statuses"]["1"]["source_identity_valid"] is False
    assert out["lesson_statuses"]["1"]["time_valid"] is False
    assert out["lesson_score_aggregation"]["score_1_to_10"] is None


def test_lesson25_rejects_wrapper_result_instrument_identity_conflict():
    lessons = _lessons()
    lessons["1"]["instrument_id"] = "BINANCE:SPOT:ETHUSDT"
    lessons["1"]["result"]["score"] = 8
    out = _aggregate(lessons=lessons)
    assert out["lesson_statuses"]["1"]["status"] == "invalid_data"
    assert out["candidate_instrument_binding"]["status"] == "no_scored_lesson_evidence"
    assert out["genesis_score"] is None


def test_lesson25_rejects_malformed_instrument_identity_even_if_nested_value_is_valid():
    lessons = _lessons()
    lessons["1"]["instrument_id"] = 12345
    lessons["1"]["result"]["score"] = 8
    out = _aggregate(lessons=lessons)
    assert out["lesson_statuses"]["1"]["status"] == "invalid_data"
    assert out["lesson_statuses"]["1"]["instrument_metadata_valid"] is False
    assert out["lesson_score_aggregation"]["eligible_lesson_ids"] == []


def test_lesson25_rejects_two_conflicting_instrument_fields_in_same_wrapper():
    lessons = _lessons()
    lessons["1"]["instrument_id"] = "BINANCE:SPOT:BTCUSDT"
    lessons["1"]["candidate_instrument_id"] = "BINANCE:SPOT:ETHUSDT"
    lessons["1"]["result"]["score"] = 8
    out = _aggregate(lessons=lessons)
    assert out["lesson_statuses"]["1"]["status"] == "invalid_data"
    assert out["lesson_statuses"]["1"]["instrument_metadata_valid"] is False
    assert out["lesson_score_aggregation"]["eligible_lesson_ids"] == []


def test_partial_lesson_score_uses_mean_of_other_verified_lesson_scores():
    lessons = _lessons()
    lessons["1"]["result"]["score"] = 8
    lessons["2"]["result"]["score"] = 6
    lessons["3"]["result"]["score"] = 10
    # Lesson 4 has no score; lesson 5 abstains despite carrying a number.
    lessons["5"]["result"]["score"] = 2
    lessons["5"]["result"]["status"] = "partial"
    # Out-of-range and checkpoint values must never enter the average.
    lessons["6"]["result"]["score"] = 11
    lessons["20"]["result"]["score"] = 10

    out = _aggregate(lessons=lessons)
    score = out["lesson_score_aggregation"]

    assert score["status"] == "available"
    assert score["score_1_to_10"] == 8.0
    assert score["eligible_lesson_ids"] == [1, 2, 3]
    assert score["excluded_lessons"]["4"] == "LESSON_SCORE_MISSING"
    assert score["excluded_lessons"]["5"] == "LESSON_ABSTAINED_OR_UNAVAILABLE"
    assert score["excluded_lessons"]["6"] == "LESSON_SCORE_INVALID"
    assert "20" not in score["eligible_lesson_ids"]
    assert score["missing_or_abstaining_lessons_are_zero"] is False
    assert score["missing_or_abstaining_lessons_are_imputed"] is False
    assert out["genesis_score"] == 8.0
    # A numerical mean is not a calibrated trading verdict or order approval.
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False


def test_lesson_score_aggregation_rejects_conflicting_or_unverified_scores():
    lessons = _lessons()
    lessons["1"]["score"] = 9
    lessons["1"]["result"]["score"] = 8
    lessons["2"]["result"]["score"] = 7
    lessons["2"]["available_at_ms"] = NOW + 1
    out = _aggregate(lessons=lessons)

    aggregate = out["lesson_score_aggregation"]
    assert aggregate["score_1_to_10"] is None
    assert aggregate["excluded_lessons"]["1"] == "SCORE_METADATA_CONFLICT"
    assert aggregate["excluded_lessons"]["2"] == "TIME_OR_SOURCE_VALIDATION_FAILED"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_no_lesson_scores_does_not_fabricate_a_mean():
    out = _aggregate()
    aggregate = out["lesson_score_aggregation"]
    assert aggregate["status"] == "no_eligible_lesson_scores"
    assert aggregate["score_1_to_10"] is None
    assert aggregate["eligible_lesson_count"] == 0
    assert out["genesis_score"] is None

def test_lesson23_historical_evidence_reaches_full_genesis_without_fabricated_market_score():
    day_ms = 86_400_000
    rows = []
    metrics = (
        ("active_addresses", "coinmetrics_community", "addresses_per_day"),
        ("transaction_count", "coinmetrics_community", "transactions_per_day"),
    )
    for metric, source_id, unit in metrics:
        for index, value in enumerate((100.0, 100.0, 120.0, 130.0)):
            start = NOW - 6 * day_ms + index * day_ms
            end = start + day_ms
            rows.append({
                "observation_id": f"{metric}-{index}",
                "metric": metric,
                "asset_id": "btc",
                "chain_id": "bitcoin",
                "source_id": source_id,
                "unit": unit,
                "period_start_ms": start,
                "period_end_ms": end,
                "available_at_ms": end + day_ms,
                "value": value,
            })
    policy = {
        "required_metrics": ["active_addresses", "transaction_count"],
        "current_period_count": 2,
        "baseline_period_count": 2,
        "min_samples_per_window": 2,
        "max_age_ms": 10 * day_ms,
        "positive_change_pct": 10.0,
        "negative_change_pct": 10.0,
    }

    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "foundation_payload": {},
        "context_payload": {},
        "advanced_payload": {},
        "research_payload": {
            "lesson_23_payload": {"observations": rows, "policy": policy},
        },
    })

    lesson23 = out["lesson_21_to_24"]["lessons"]["23"]
    assert lesson23["status"] == "available"
    assert lesson23["stance"] == "supports"
    assert lesson23["activity_state"] == "broad_activity_expansion"
    assert lesson23["score"] is None
    assert lesson23["source_ids"] == ["coinmetrics_community"]
    assert out["consensus"]["lesson_statuses"]["23"]["status"] == "available"
    assert out["consensus"]["lesson_statuses"]["23"]["source_identity_valid"] is True
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False
