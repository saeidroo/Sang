from backend.learning.storm_genesis_consensus import aggregate_genesis_evidence, run_full_genesis_evidence

NOW = 1_800_000_000_000


def _lessons():
    lesson_ids = [*range(1, 25), *range(26, 30)]
    return {
        str(i): {
            "result": {
                "lesson": i, "status": "available", "score": None,
                **({"evidence_gate": "pass",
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
    return {
        "status": "available", "source_id": "daily-candle-training-v1",
        "available_at_ms": NOW-1000,
        "trained_rule_ids": ["doji", "engulfing", "hammer"],
    }


def _daily_observations():
    return {
        "status": "available", "source_id": "daily-ohlcv-provider",
        "available_at_ms": NOW-500, "as_of_ms": NOW-500,
        "timezone": "UTC", "fully_closed": True,
        "bars": [
            {"open_time_ms": NOW-172_800_000, "close_time_ms": NOW-86_400_000,
             "available_at_ms": NOW-86_400_000, "evidence_id": "daily-bar-1"},
            {"open_time_ms": NOW-86_400_000, "close_time_ms": NOW-5000,
             "available_at_ms": NOW-5000, "evidence_id": "daily-bar-2"},
        ],
    }


def _aggregate(lessons=None, training=None, daily=None, **kwargs):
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
    assert out["lesson_20_coordination_checkpoint"]["independent_vote"] is False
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


def test_known_lesson_abstention_statuses_are_not_misclassified_as_invalid():
    lessons = _lessons()
    known_abstentions = {
        "10": "insufficient_universe",
        "11": "incompatible_market_metadata",
        "12": "insufficient_or_stale_evidence",
    }
    for lesson_id, status in known_abstentions.items():
        lessons[lesson_id]["result"]["status"] = status

    out = _aggregate(lessons=lessons)

    assert "INVALID_LESSON_STATUS_OR_STANCE" not in out["reason_codes"]
    assert set(known_abstentions).isdisjoint(
        {str(value) for value in out["coverage"]["missing_lessons"]}
    )
    assert set(int(value) for value in known_abstentions) <= set(out["coverage"]["partial_lessons"])
    for lesson_id, status in known_abstentions.items():
        assert out["lesson_statuses"][lesson_id]["status"] == status
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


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


def test_partial_lesson_3_blocks_lesson30_integration_gate(monkeypatch):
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
    assert out["integration_gate"] == "blocked"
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



def test_lesson27_flows_through_full_genesis_runner_as_neutral_risk_context():
    minute_ms = 60_000
    returns = [
        {
            "close_time_ms": NOW - (5-index) * minute_ms,
            "available_at_ms": NOW - (5-index) * minute_ms,
            "return_pct": value,
            "source_id": "integration-returns-feed",
            "instrument_id": "BTC-USDT",
            "evidence_id": f"integration-btc-return-{index}",
        }
        for index, value in enumerate((1, -1, 2, -2, 3, -3))
    ]
    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "market_dynamics_payload": {
            "returns": returns,
            "volatility_policy": {
                "source_id": "integration-returns-feed",
                "instrument_id": "BTC-USDT",
                "interval_ms": minute_ms,
                "min_samples": 5,
                "max_age_ms": 10 * minute_ms,
                "high_persistence_threshold": 0.1,
            },
        },
    })

    lesson = out["lesson_26_to_29"]["lessons"]["27"]
    assert lesson["status"] == "available"
    assert lesson["volatility_persistence_state"] == "high_volatility_clustering"
    assert lesson["stance"] == "neutral"
    assert lesson["risk_context_only"] is True
    assert out["consensus"]["lesson_statuses"]["27"]["status"] == "available"
    volatility_domain = out["consensus"]["domains"]["volatility_persistence"]
    assert volatility_domain["available_lessons"] == [27]
    assert volatility_domain["stance_summary"]["neutral"] == [27]
    assert volatility_domain["stance_summary"]["contradicts"] == []
    assert out["lesson_30_final_integration_audit"]["lesson_statuses"]["27"] == "available"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False

def test_full_runner_routes_attested_lesson28_into_market_dynamics_without_trade_activation():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    snapshot = NOW - 100
    window_start = snapshot - 86_400_000
    members = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    values = {"BTCUSDT": 4.0, "ETHUSDT": 1.0, "SOLUSDT": 2.0}
    observations = [
        {
            "instrument_id": symbol,
            "source_id": "historical-daily-return-feed",
            "snapshot_time_ms": snapshot,
            "available_at_ms": NOW - 50,
            "return_pct": value,
            "evidence_id": f"daily-return:{symbol}:{snapshot}",
            "return_window_start_ms": window_start,
            "return_window_end_ms": snapshot,
        }
        for symbol, value in values.items()
    ]
    manifest = {
        "universe_id": "historical-spot-usdt-test",
        "source_id": "binance-vision-historical-index",
        "evidence_id": "universe-manifest:test",
        "snapshot_time_ms": snapshot,
        "available_at_ms": NOW - 40,
        "member_instrument_ids": members,
        "member_count": len(members),
        "membership_rule": "all cohort symbols with both daily archive endpoints",
        "completeness_attested": True,
        "attestation_type": "historical_archive_index_scan",
    }
    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "market_dynamics_payload": {
            "peer_observations": observations,
            "peer_policy": {
                "min_assets": 3,
                "max_age_ms": 1_000,
                "relative_strength_threshold_pct": 1.0,
                "snapshot_time_ms": snapshot,
                "candidate_instrument_id": "BTCUSDT",
                "return_window_start_ms": window_start,
                "return_window_end_ms": snapshot,
                "return_window_ms": 86_400_000,
                "universe_manifest": manifest,
                # This legacy switch is intentionally irrelevant.
                "survivorship_controlled": False,
            },
        },
    })
    lesson28 = out["lesson_26_to_29"]["lessons"]["28"]
    assert lesson28["status"] == "available"
    assert lesson28["stance"] == "supports"
    assert lesson28["candidate_instrument_id"] == "BTCUSDT"
    assert lesson28["return_window_verified"] is True
    assert lesson28["survivorship_bias_controlled"] is True
    assert lesson28["independent_source_authentication"] is False
    assert lesson28["score"] is None  # no uncalibrated 1-10 trade score
    consensus_domain = out["lesson_25_final_coordination"]["domains"]["cross_sectional_strength"]
    assert consensus_domain["available_lessons"] == [28]
    assert consensus_domain["stance_summary"]["supports"] == [28]
    # Genesis remains SHADOW_ONLY and this lesson is evidence, not an order.
    assert out["mode"] == "SHADOW_ONLY"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False
    assert out["affects_radar_order"] is False


def test_lesson29_flows_through_full_genesis_as_non_directional_concentration_risk():
    snapshot = NOW - 100
    exposures = [
        {
            "exposure_id": "portfolio-btc",
            "instrument_id": "BTCUSDT",
            "risk_bucket": "crypto-majors",
            "weight": 0.75,
            "source_id": "historical-portfolio-snapshot",
            "snapshot_time_ms": snapshot,
            "available_at_ms": NOW - 10,
            "evidence_id": "historical-exposure-btc",
        },
        {
            "exposure_id": "portfolio-other",
            "instrument_id": "OTHER",
            "risk_bucket": "other",
            "weight": 0.25,
            "source_id": "historical-portfolio-snapshot",
            "snapshot_time_ms": snapshot,
            "available_at_ms": NOW - 10,
            "evidence_id": "historical-exposure-other",
        },
    ]
    output = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "market_dynamics_payload": {
            "candidate_exposures": exposures,
            "exposure_policy": {
                "source_id": "historical-portfolio-snapshot",
                "snapshot_time_ms": snapshot,
                "available_at_ms": NOW - 5,
                "max_age_ms": 1_000,
                "max_single_bucket_weight": 0.60,
                "max_concentration_hhi": 0.50,
            },
        },
    })

    lesson29 = output["lesson_26_to_29"]["lessons"]["29"]
    assert lesson29["status"] == "available"
    assert lesson29["concentration_hhi"] == 0.625
    assert lesson29["high_concentration_risk_flag"] is True
    assert lesson29["stance"] == "neutral"
    assert lesson29["directional_vote"] is False
    assert lesson29["risk_context_only"] is True

    consensus = output["consensus"]
    assert consensus["lesson_statuses"]["29"]["status"] == "available"
    domain = consensus["domains"]["candidate_exposure_risk"]
    assert domain["available_lessons"] == [29]
    assert domain["stance_summary"]["neutral"] == [29]
    assert domain["stance_summary"]["contradicts"] == []

    lesson30 = output["lesson_30_final_integration_audit"]
    assert lesson30["lesson_statuses"]["29"] == "available"
    assert output["mode"] == "SHADOW_ONLY"
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
    assert output["real_orders_enabled"] is False
    assert output["affects_radar_membership"] is False
    assert output["affects_radar_order"] is False
    assert output["affects_radar_rank"] is False



def test_consensus_rejects_malformed_source_identity_list_in_lesson_result():
    lessons = _lessons()
    lessons["7"]["result"]["source_ids"] = "provider-7"
    out = _aggregate(lessons=lessons)
    assert out["coverage"]["invalid_identity_lessons"] == [7]
    assert out["lesson_statuses"]["7"]["status"] == "invalid_data"
    assert "LESSON_PROVENANCE_IDENTITY_MALFORMED_OR_DUPLICATED" in out["reason_codes"]


def test_consensus_rejects_duplicate_evidence_ids_in_lesson_wrapper():
    lessons = _lessons()
    lessons["8"]["evidence_ids"] = ["same-evidence", " same-evidence "]
    out = _aggregate(lessons=lessons)
    assert out["coverage"]["invalid_identity_lessons"] == [8]
    assert out["lesson_statuses"]["8"]["status"] == "invalid_data"


def test_consensus_rejects_empty_event_identity_in_lesson_result():
    lessons = _lessons()
    lessons["9"]["result"]["event_ids"] = ["event-9", ""]
    out = _aggregate(lessons=lessons)
    assert out["coverage"]["invalid_identity_lessons"] == [9]
    assert out["lesson_statuses"]["9"]["status"] == "invalid_data"


def test_consensus_accepts_identity_lists_when_absent_or_well_formed():
    lessons = _lessons()
    lessons["10"]["result"].pop("evidence_ids", None)
    lessons["10"]["result"]["source_ids"] = ["provider-10", "provider-10-secondary"]
    out = _aggregate(lessons=lessons)
    assert out["coverage"]["invalid_identity_lessons"] == []
    assert out["lesson_statuses"]["10"]["status"] == "available"



def test_consensus_rejects_malformed_or_duplicate_trained_rule_identity():
    training = _training()
    training["trained_rule_ids"] = ["valid-rule", "", "other-rule"]
    out = _aggregate(training=training)
    assert out["previous_day_candle_evidence"]["training"]["usable"] is False
    assert out["previous_day_candle_evidence"]["training"]["invalid_rule_identity"] is True
    assert out["previous_day_candle_evidence"]["training"]["trained_rule_count"] == 0

    training = _training()
    training["trained_rule_ids"] = ["same-rule", "same-rule"]
    out = _aggregate(training=training)
    assert out["previous_day_candle_evidence"]["training"]["usable"] is False
    assert out["previous_day_candle_evidence"]["training"]["invalid_rule_identity"] is True


def test_consensus_rejects_daily_candle_observations_without_unique_evidence_ids():
    daily = _daily_observations()
    daily["bars"][1]["evidence_id"] = daily["bars"][0]["evidence_id"]
    out = _aggregate(daily=daily)
    assert out["previous_day_candle_evidence"]["observations"]["usable"] is False
    assert out["previous_day_candle_evidence"]["observations"]["invalid_bar_count"] == 1

    daily = _daily_observations()
    del daily["bars"][0]["evidence_id"]
    out = _aggregate(daily=daily)
    assert out["previous_day_candle_evidence"]["observations"]["usable"] is False


def test_consensus_rejects_overlapping_daily_candle_observations():
    daily = _daily_observations()
    daily["bars"][0]["close_time_ms"] = NOW-80_000_000
    daily["bars"][0]["available_at_ms"] = NOW-80_000_000
    out = _aggregate(daily=daily)
    assert out["previous_day_candle_evidence"]["observations"]["usable"] is False
    assert out["previous_day_candle_evidence"]["observations"]["invalid_bar_count"] == 1


def test_full_runner_trains_lesson26_from_verified_historical_1d_archive():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    day = 86_400_000
    bars = []
    for index in range(20):
        opened = NOW - (22 - index) * day
        closed = opened + day - 1
        bars.append({
            "evidence_id": f"history:train:{index}",
            "open_time_ms": opened, "close_time_ms": closed,
            "available_at_ms": closed,
            "open": 100, "high": 104, "low": 99, "close": 103,
        })
    evaluation_open = NOW - day
    bars.append({
        "evidence_id": "history:evaluation:1",
        "open_time_ms": evaluation_open, "close_time_ms": NOW - 1,
        "available_at_ms": NOW - 1,
        "open": 100, "high": 104, "low": 99, "close": 103,
    })

    output = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "lesson26_daily_history": {
            "status": "available", "source_id": "historical-1d-provider",
            "timeframe": "1d", "available_at_ms": NOW - 1,
            "live_network_used": False, "source_venue_mixing": False,
            "bars": bars,
        },
        "lesson26_training_cutoff_time_ms": NOW - 2 * day,
        "lesson26_evaluation_start_time_ms": NOW - day,
        "previous_day_training_policy": {
            "min_samples": 20, "min_rule_samples": 3,
        },
    })

    market = output["lesson_26_to_29"]
    lesson26 = market["lessons"]["26"]
    candle_gate = output["consensus"]["previous_day_candle_evidence"]
    lesson30_candle_gate = output["lesson_30_final_integration_audit"]["previous_day_candle_learning"]

    assert market["lesson26_input_mode"] == "history_1d_split"
    assert market["lesson26_history_adapter"]["point_in_time_split_verified"] is True
    assert lesson26["status"] == "available"
    assert lesson26["training_sample_count"] == 20
    assert lesson26["pattern_matching_status"] == "evaluated"
    assert lesson26["matched_rule_ids"]
    assert lesson26["matched_observation_count"] == 1
    assert candle_gate["training"]["usable"] is True
    assert candle_gate["observations"]["usable"] is True
    assert candle_gate["both_components_usable"] is True
    assert lesson30_candle_gate["status"] == "available"
    assert lesson30_candle_gate["training_sample_count"] == 20
    assert lesson30_candle_gate["daily_bar_count"] == 1
    assert lesson30_candle_gate["matched_rule_ids"] == lesson26["matched_rule_ids"]
    assert lesson26["score"] is None
    assert lesson26["stance"] == "neutral"
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
    assert output["real_orders_enabled"] is False


def test_full_runner_never_invents_missing_lesson26_history_evidence_identity():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    day = 86_400_000
    bars = []
    for index in range(20):
        opened = NOW - (22 - index) * day
        closed = opened + day - 1
        bars.append({
            "evidence_id": f"history:train:{index}",
            "open_time_ms": opened, "close_time_ms": closed,
            "available_at_ms": closed,
            "open": 100, "high": 104, "low": 99, "close": 103,
        })
    evaluation_open = NOW - day
    bars.append({
        "open_time_ms": evaluation_open, "close_time_ms": NOW - 1,
        "available_at_ms": NOW - 1,
        "open": 100, "high": 104, "low": 99, "close": 103,
    })

    output = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "lesson26_daily_history": {
            "status": "available", "source_id": "historical-1d-provider",
            "timeframe": "1d", "available_at_ms": NOW - 1,
            "live_network_used": False, "source_venue_mixing": False,
            "bars": bars,
        },
        "lesson26_training_cutoff_time_ms": NOW - 2 * day,
        "lesson26_evaluation_start_time_ms": NOW - day,
        "previous_day_training_policy": {
            "min_samples": 20, "min_rule_samples": 3,
        },
    })

    lesson26 = output["lesson_26_to_29"]["lessons"]["26"]
    assert lesson26["status"] == "invalid_data"
    assert lesson26["reason"] == "daily_ohlc_time_or_identity_invalid"
    assert lesson26["score"] is None
    assert lesson26["stance"] == "unknown"
    assert output["genesis_score"] is None
    assert output["real_orders_enabled"] is False
