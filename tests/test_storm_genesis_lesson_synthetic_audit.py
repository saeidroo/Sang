"""Coverage audit: every Genesis lesson has a named synthetic/fixture test.

This manifest does not claim that fixture data is live market data. It makes the
existing deterministic lesson fixtures auditable and prevents a lesson from
silently disappearing from the regression suite.
"""
from __future__ import annotations

import ast
from pathlib import Path

# lesson_id: (test module, representative test function)
LESSON_FIXTURE_AUDIT = {
    1: ("test_storm_genesis_foundation.py", "test_normalizer_sorts_and_excludes_unclosed_and_future_bars"),
    2: ("test_storm_genesis_foundation.py", "test_candle_geometry_fields_are_bounded"),
    3: ("test_storm_genesis_foundation.py", "test_return_risk_metrics_and_drawdown"),
    4: ("test_storm_genesis_foundation.py", "test_volume_quality_uses_prior_only_baseline"),
    5: ("test_storm_genesis_foundation.py", "test_swing_detection_only_emits_confirmed_pivots"),
    6: ("test_storm_genesis_context.py", "test_volatility_classifies_low_normal_and_high_against_prior_distribution"),
    7: ("test_storm_genesis_context.py", "test_zones_require_confirmed_structure"),
    8: ("test_storm_genesis_context.py", "test_order_flow_uses_explicit_aggressor_side"),
    9: ("test_storm_genesis_context.py", "test_derivatives_preserve_units_and_no_oi_direction"),
    10: ("test_storm_genesis_context.py", "test_breadth_computes_dominance_only_with_verified_complete_universe_metadata"),
    11: ("test_storm_genesis_advanced.py", "test_correlation_joins_exact_timestamps_and_reports_beta"),
    12: ("test_storm_genesis_advanced.py", "test_regime_synchronization_marks_btc_structure_breadth_divergence"),
    13: ("test_storm_genesis_advanced.py", "test_capital_flow_is_separate_and_sums_only_matching_source_and_unit"),
    14: ("test_storm_genesis_advanced.py", "test_liquidation_cascade_requires_all_three_independent_components"),
    15: ("test_storm_genesis_advanced.py", "test_data_integrity_reuses_canonical_normalizer_and_never_fills_gaps"),
    16: ("test_storm_genesis_extended.py", "test_lesson16_accepts_future_scheduled_event_only_when_published_before_cutoff"),
    17: ("test_storm_genesis_extended.py", "test_lesson17_uses_source_group_balanced_sentiment_and_emits_stance"),
    18: ("test_storm_genesis_extended.py", "test_lesson18_measures_announced_future_unlock_without_claiming_selling"),
    19: ("test_storm_genesis_extended.py", "test_lesson19_computes_two_sided_slippage_fees_and_policy_gate"),
    20: ("test_storm_genesis_consensus.py", "test_lesson20_checkpoint_has_no_independent_vote_in_domain_aggregation"),
    21: ("test_storm_genesis_research.py", "test_lesson21_aligns_confirmed_multitimeframe_structure"),
    22: ("test_storm_genesis_research.py", "test_lesson22_accepts_cross_venue_quotes_within_explicit_policy"),
    23: ("test_storm_genesis_research.py", "test_lesson23_detects_broad_network_activity_expansion"),
    24: ("test_storm_genesis_research.py", "test_lesson24_builds_hindsight_labels_and_purges_chronological_train_overlap"),
    25: ("test_storm_genesis_consensus.py", "test_full_pipeline_runs_all_24_lessons_and_lesson25_vote_stays_unknown"),
    26: ("test_storm_genesis_market_dynamics.py", "test_lesson26_builds_descriptive_rules_from_past_closed_candles_only"),
    27: ("test_storm_genesis_market_dynamics.py", "test_lesson27_measures_abs_return_persistence_without_forecast"),
    28: ("test_storm_genesis_market_dynamics.py", "test_lesson28_requires_source_attested_universe_and_common_return_window"),
    29: ("test_storm_genesis_market_dynamics.py", "test_lesson29_detects_concentration_as_risk_context_not_bearish_vote"),
    30: ("test_storm_genesis_market_dynamics.py", "test_lesson30_is_non_voting_and_fails_closed_on_missing_lessons"),
    31: ("test_storm_genesis_lessons_31_35.py", "test_lesson31_volume_weighted_auction_value_is_closed_bar_and_side_aware"),
    32: ("test_storm_genesis_lessons_31_35.py", "test_lesson32_downside_expected_shortfall_is_historical_and_fail_closed"),
    33: ("test_storm_genesis_lessons_31_35.py", "test_lesson33_requires_multiple_independent_venues_and_detects_peg_stress"),
    34: ("test_storm_genesis_lessons_31_35.py", "test_lesson34_operational_health_is_separate_from_quote_price_checks"),
    35: ("test_storm_genesis_lessons_31_35.py", "test_lesson35_domain_balanced_vote_requires_all_lessons_and_audit"),
    36: ("test_storm_genesis_lessons_36_40.py", "test_lesson36_funding_pressure_is_candidate_side_aware_and_multi_venue"),
    37: ("test_storm_genesis_lessons_36_40.py", "test_lesson37_options_surface_requires_same_source_call_put_pairs_and_multiple_tenors"),
    38: ("test_storm_genesis_lessons_36_40.py", "test_lesson38_liquidity_resilience_uses_unique_shocks_and_recovery_time"),
    39: ("test_storm_genesis_lessons_36_40.py", "test_lesson39_spot_perpetual_basis_requires_independent_venues"),
    40: ("test_storm_genesis_lessons_36_40.py", "test_lesson40_requires_all_39_and_lesson35_ready_but_never_approves_trade"),
    41: ("test_storm_genesis_lessons_41_45.py", "test_lesson41_liquidations_are_side_aware_and_event_unique"),
    42: ("test_storm_genesis_lessons_41_45.py", "test_lesson42_open_interest_reports_regime_without_directional_vote"),
    43: ("test_storm_genesis_lessons_41_45.py", "test_lesson43_order_book_imbalance_is_candidate_side_aligned"),
    44: ("test_storm_genesis_lessons_41_45.py", "test_lesson44_aggressor_flow_rejects_duplicate_trade_ids"),
    45: ("test_storm_genesis_lessons_41_45.py", "test_lesson45_requires_complete_unique_provenance_and_lesson40_ready"),
    46: ("test_storm_genesis_lessons_46_50.py", "test_lesson46_uses_only_closed_bars_and_detects_volatility_shock"),
    47: ("test_storm_genesis_lessons_46_50.py", "test_lesson47_measures_funding_dispersion_not_direction"),
    48: ("test_storm_genesis_lessons_46_50.py", "test_lesson48_is_derived_and_non_voting"),
    49: ("test_storm_genesis_lessons_46_50.py", "test_lesson49_measures_cross_venue_depth_fragmentation"),
    50: ("test_storm_genesis_lessons_46_50.py", "test_lesson50_requires_all_prior_lessons_and_lesson45_audit"),
    51: ("test_storm_genesis_lessons_51_55.py", "test_lesson51_validates_and_measures_dated_futures_curve"),
    52: ("test_storm_genesis_lessons_51_55.py", "test_lesson52_computes_reported_spot_volume_concentration_only"),
    53: ("test_storm_genesis_lessons_51_55.py", "test_lesson53_requires_synchronized_multi_asset_return_series"),
    54: ("test_storm_genesis_lessons_51_55.py", "test_lesson54_requires_declared_complete_calendar_coverage"),
    55: ("test_storm_genesis_lessons_51_55.py", "test_lesson55_is_non_voting_and_requires_lesson50_and_all_evidence"),
    56: ("test_storm_genesis_lessons_56_64.py", "test_lesson56_builds_stable_provider_bound_article_identity_and_rejects_bad_hosts"),
    57: ("test_storm_genesis_lessons_56_64.py", "test_lesson57_uses_explicit_alias_registry_only"),
    58: ("test_storm_genesis_lessons_56_64.py", "test_lesson58_clusters_syndicated_duplicates_without_multiplying_events"),
    59: ("test_storm_genesis_lessons_56_64.py", "test_lesson59_measures_only_closed_bars_and_makes_no_causal_claim"),
    60: ("test_storm_genesis_lessons_56_64.py", "test_lesson60_requires_complete_stage_and_lesson55_ready"),
    61: ("test_storm_genesis_lessons_56_64.py", "test_lesson61_rejects_stale_fallback_even_when_cache_contains_data"),
    62: ("test_storm_genesis_lessons_56_64.py", "test_lesson62_accepts_explicit_correction_and_retraction_lineage"),
    63: ("test_storm_genesis_lessons_56_64.py", "test_lesson64_marks_packet_not_ready_when_lifecycle_metadata_is_missing"),
    64: ("test_storm_genesis_lessons_56_64.py", "test_lesson64_bridges_actual_news_payload_without_inventing_sentiment_or_trade_approval"),
}


def _test_function_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }


def test_every_genesis_lesson_has_a_named_fixture_regression_test():
    tests_dir = Path(__file__).parent
    assert set(LESSON_FIXTURE_AUDIT) == set(range(1, 65))
    missing = []
    for lesson_id, (filename, test_name) in LESSON_FIXTURE_AUDIT.items():
        path = tests_dir / filename
        if not path.is_file() or test_name not in _test_function_names(path):
            missing.append((lesson_id, filename, test_name))
    assert not missing, f"Genesis lessons missing fixture test coverage: {missing}"


def test_fixture_audit_does_not_mislabel_quality_grades_as_market_scores():
    from backend.learning.storm_genesis_lesson_quality_report import build_lesson_quality_report
    from backend.learning.storm_genesis_curriculum_grading import build_curriculum_grading

    report = build_lesson_quality_report(build_curriculum_grading())
    assert report["grade_semantics"] == "implementation_quality_not_market_direction_or_profit_probability"
    assert report["market_score_activated"] is False
    assert report["scored_lesson_count"] == 14
    assert report["descriptive_lesson_count"] == 50
