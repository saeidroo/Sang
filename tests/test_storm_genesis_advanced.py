from backend.learning.storm_genesis_advanced import (
    analyze_data_integrity,
    analyze_binance_bookdepth_depth_stress,
    analyze_leverage_liquidation_cascade,
    analyze_liquidity_stress_and_capital_flow,
    analyze_market_correlation,
    run_advanced,
    synthesize_market_regime,
)

NOW = 1_800_000_000_000


def _metadata():
    return {
        "asset": {"timeframe_ms": 86_400_000, "quote_currency": "USD",
                  "return_unit": "log_return"},
        "benchmark": {"timeframe_ms": 86_400_000, "quote_currency": "USD",
                      "return_unit": "log_return"},
    }


def _returns(n=40, *, stale_latest=False):
    asset, benchmark = [], []
    for i in range(n):
        stamp = NOW - (n-i) * 86_400_000
        available = stamp if not (stale_latest and i == n-1) else stamp
        x = (i % 7 - 3) / 1000
        y = 2.0 * x + 0.0001
        asset.append({"timestamp_ms": stamp, "available_at_ms": available,
                      "return_value": y})
        benchmark.append({"timestamp_ms": stamp, "available_at_ms": available,
                          "return_value": x})
    if stale_latest:
        for row in asset + benchmark:
            row["timestamp_ms"] -= 5 * 86_400_000
            row["available_at_ms"] = row["timestamp_ms"]
    else:
        asset[-1]["available_at_ms"] = NOW - 1000
        benchmark[-1]["available_at_ms"] = NOW - 1000
    return asset, benchmark


def test_correlation_joins_exact_timestamps_and_reports_beta():
    asset, benchmark = _returns()
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        windows=(20, 30), min_samples=20,
    )
    assert out["status"] == "available"
    assert out["correlation"] > 0.999999
    assert abs(out["beta"] - 2.0) < 1e-8
    assert out["rolling"]["20"]["sample_count"] == 20
    assert out["score"] is None


def test_correlation_does_not_zero_fill_missing_timestamps():
    asset, benchmark = _returns()
    benchmark.pop(10)
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        windows=(20,), min_samples=20,
    )
    assert out["sample_count"] == 39
    assert out["missing_join_count"] == 1
    assert out["status"] == "partial"


def test_correlation_historical_samples_are_not_misclassified_as_stale():
    asset, benchmark = _returns(90)
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        windows=(30, 60, 90), min_samples=30, max_age_ms=120_000,
    )
    assert out["sample_count"] == 90
    assert out["rolling"]["90"]["status"] == "available"


def test_correlation_rejects_incompatible_quote_or_timeframe():
    asset, benchmark = _returns()
    bad = {"timeframe_ms": 60_000, "quote_currency": "EUR",
           "return_unit": "log_return"}
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"], benchmark_metadata=bad,
    )
    assert out["status"] == "incompatible_market_metadata"
    assert out["correlation"] is None


def test_correlation_rejects_zero_variance_without_fake_zero():
    asset = [{"timestamp_ms": NOW-5000+i, "available_at_ms": NOW-100,
              "return_value": 0.0} for i in range(25)]
    benchmark = [{"timestamp_ms": NOW-5000+i, "available_at_ms": NOW-100,
                  "return_value": float(i)} for i in range(25)]
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        windows=(20,), min_samples=20,
    )
    assert out["status"] == "unavailable_zero_variance"
    assert out["correlation"] is None
    assert out["beta"] is None


def _structure():
    return {
        "status": "available", "structure": "uptrend_structure",
        "observation_time_ms": NOW-1000, "lookahead_safe": True,
        "interval_integrity": True, "score": None,
    }


def _volatility():
    return {
        "status": "available", "regime": "normal",
        "quality": {"observed_at_ms": NOW-1000,
                    "timestamps_strictly_increasing": True,
                    "interval_spacing_verified": True},
        "score": None,
    }


def _breadth():
    return {
        "status": "available", "universe_complete": True,
        "universe_is_point_in_time": True, "asset_count": 100,
        "universe_timestamp_ms": NOW-1000, "advancers": 80,
        "decliners": 20, "unchanged": 0, "score": None,
    }


def test_regime_synchronization_is_aggregation_not_an_independent_score():
    out = synthesize_market_regime(
        _structure(), _volatility(), _breadth(), observed_at_ms=NOW
    )
    assert out["status"] == "available"
    assert out["market_regime"] == "aligned_bullish"
    assert out["source_lessons"] == [5, 6, 10, 11]
    assert out["score"] is None
    assert out["is_aggregation_not_independent_signal"] is True


def test_regime_synchronization_marks_btc_structure_breadth_divergence():
    breadth = {**_breadth(), "asset_count": 100, "advancers": 15,
               "decliners": 70, "unchanged": 15}
    out = synthesize_market_regime(
        _structure(), _volatility(), breadth, observed_at_ms=NOW
    )
    assert out["market_regime"] == "divergent"


def test_regime_synchronization_rejects_stale_and_incomplete_breadth():
    breadth = {**_breadth(), "status": "partial", "universe_complete": False}
    out = synthesize_market_regime(
        _structure(), _volatility(), breadth, observed_at_ms=NOW
    )
    assert out["market_regime"] == "unknown"
    assert out["status"] == "partial"


def _liquidity_snapshots():
    rows = []
    spreads = [1.0, 1.1, 0.9, 1.0, 3.0, 3.2]
    depths = [100.0, 105.0, 95.0, 100.0, 40.0, 35.0]
    for i, (spread, depth) in enumerate(zip(spreads, depths)):
        stamp = NOW - (len(spreads)-i) * 1000
        rows.append({
            "timestamp_ms": stamp, "available_at_ms": stamp,
            "instrument_id": "BTC-PERP", "quote_currency": "USD",
            "depth_levels": 10, "spread_bps": spread,
            "bid_depth_quote": depth/2, "ask_depth_quote": depth/2,
        })
    return rows


def test_liquidity_stress_requires_prior_baseline_and_persistence():
    out = analyze_liquidity_stress_and_capital_flow(
        _liquidity_snapshots(), [],
        observed_at_ms=NOW, instrument_id="BTC-PERP",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2.0, "depth_ratio_max": 0.6},
        baseline_window=4, min_baseline_samples=3, persistence_count=2,
        max_age_ms=20_000,
    )
    assert out["status"] == "partial"
    stress = out["liquidity_stress"]
    assert stress["rule_result"] == "stress_persistent_by_configured_rule"
    assert stress["persistence_observations"] == 2
    assert stress["latest"]["spread_ratio"] > 2


def test_capital_flow_is_separate_and_sums_only_matching_source_and_unit():
    flows = [
        {"timestamp_ms": NOW-1000, "available_at_ms": NOW-1000,
         "instrument_id": "BTC", "direction": "inflow", "amount": 10,
         "unit": "BTC", "source": "exchange-labels", "event_id": "a"},
        {"timestamp_ms": NOW-900, "available_at_ms": NOW-900,
         "instrument_id": "BTC", "direction": "outflow", "amount": 4,
         "unit": "BTC", "source": "exchange-labels", "event_id": "b"},
        {"timestamp_ms": NOW-800, "available_at_ms": NOW-800,
         "instrument_id": "BTC", "direction": "inflow", "amount": 100,
         "unit": "USD", "source": "issuer-feed", "event_id": "c"},
    ]
    out = analyze_liquidity_stress_and_capital_flow(
        [], flows, observed_at_ms=NOW, instrument_id="BTC",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
        max_age_ms=5000,
    )
    groups = out["capital_flow"]["groups"]
    assert len(groups) == 2
    btc = next(row for row in groups if row["unit"] == "BTC")
    assert btc["net_flow"] == 6
    assert out["capital_flow_is_not_order_flow"] is True


def test_liquidity_rejects_instrument_mismatch():
    rows = _liquidity_snapshots()
    rows[0] = {**rows[0], "instrument_id": "ETH-PERP"}
    out = analyze_liquidity_stress_and_capital_flow(
        rows, [], observed_at_ms=NOW, instrument_id="BTC-PERP",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
        baseline_window=4, min_baseline_samples=3, max_age_ms=20_000,
    )
    assert out["status"] == "partial"
    assert out["liquidity_stress"]["status"] == "partial"
    assert out["liquidity_stress"]["rejected"]["identity_mismatch"] == 1


def _cascade_inputs():
    events = []
    baseline_amounts = [8, 9, 10, 11, 12]
    for i, amount in enumerate(baseline_amounts):
        events.append({
            "timestamp_ms": NOW-(i+1)*1000-500,
            "available_at_ms": NOW-(i+1)*1000-400,
            "instrument_id": "BTC-PERP", "notional": amount,
            "unit": "USD", "side": "long", "source": "venue-liquidation",
            "event_id": f"base-{i}",
        })
    events.extend([
        {"timestamp_ms": NOW-800, "available_at_ms": NOW-700,
         "instrument_id": "BTC-PERP", "notional": 80, "unit": "USD",
         "side": "long", "source": "venue-liquidation", "event_id": "burst-1"},
        {"timestamp_ms": NOW-500, "available_at_ms": NOW-400,
         "instrument_id": "BTC-PERP", "notional": 70, "unit": "USD",
         "side": "short", "source": "venue-liquidation", "event_id": "burst-2"},
    ])
    oi = [
        {"timestamp_ms": NOW-5000, "available_at_ms": NOW-4900,
         "instrument_id": "BTC-PERP", "value": 1000, "unit": "contracts"},
        {"timestamp_ms": NOW-500, "available_at_ms": NOW-400,
         "instrument_id": "BTC-PERP", "value": 800, "unit": "contracts"},
    ]
    liquidity = []
    for i, (spread, depth) in enumerate([
        (1.0, 100.0), (1.1, 95.0), (0.9, 105.0), (3.0, 30.0)
    ]):
        stamp = NOW-900 if i == 3 else NOW-(4-i)*1000
        liquidity.append({
            "timestamp_ms": stamp, "available_at_ms": stamp,
            "instrument_id": "BTC-PERP", "quote_currency": "USD",
            "spread_bps": spread, "depth_quote": depth,
        })
    return events, oi, liquidity


def test_liquidation_cascade_requires_all_three_independent_components():
    events, oi, liquidity = _cascade_inputs()
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2,
            "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["status"] == "available"
    assert out["rule_supported"] is True
    assert out["cascade_hypothesis"] == "rule_supported_cascade_hypothesis"
    assert out["causality_proven"] is False
    assert out["score"] is None


def test_liquidation_cascade_stays_unknown_without_complete_event_feed():
    events, oi, liquidity = _cascade_inputs()
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={"is_complete": False},
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2,
            "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["status"] == "partial"
    assert out["cascade_hypothesis"] == "unknown_insufficient_cross_source_evidence"
    assert out["rule_supported"] is None


def test_liquidation_event_conflicting_duplicate_id_is_excluded():
    events, oi, liquidity = _cascade_inputs()
    events.append({**events[-1], "notional": 999})
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2,
            "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5, min_oi_drop_pct=5,
        max_age_ms=10_000,
    )
    assert out["liquidation_window"]["conflicting_event_ids_excluded"] == 1



def test_liquidation_cascade_requires_three_prior_liquidity_baseline_samples():
    events, oi, liquidity = _cascade_inputs()
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity[-3:], observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["status"] == "partial"
    assert out["liquidity"]["sample_count"] == 3
    assert out["liquidity"]["spread_ratio"] is None
    assert out["liquidity"]["depth_ratio"] is None
    assert out["rule_supported"] is None
    assert out["policy"]["min_liquidity_baseline_samples"] == 3


def test_liquidation_duplicate_event_id_with_different_availability_is_conflict():
    events, oi, liquidity = _cascade_inputs()
    events.append({**events[-1], "available_at_ms": events[-1]["available_at_ms"] + 1})
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["liquidation_window"]["conflicting_event_ids_excluded"] == 1
    assert out["liquidation_window"]["feed_complete"] is False
    assert out["score"] is None



def test_liquidation_cascade_allows_old_baseline_with_fresh_current_snapshot():
    events, oi, liquidity = _cascade_inputs()
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
            "is_sampled": False, "covers_all_market_liquidations": True,
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=1000,
        max_liquidity_snapshot_gap_ms=1500,
        min_liquidity_baseline_span_ms=1000,
    )
    assert out["status"] == "available"
    assert out["rule_supported"] is True
    assert out["liquidation_window"]["feed_capture_complete"] is True
    assert out["liquidation_window"]["source_feed_is_sampled"] is False
    assert out["liquidation_window"]["covers_all_market_liquidations"] is True
    assert out["liquidation_window"]["market_census_complete"] is True
    assert out["liquidity"]["baseline_sample_count"] == 3
    assert out["liquidity"]["integrity_ok"] is True


def test_liquidation_cascade_rejects_liquidity_identity_mismatch():
    events, oi, liquidity = _cascade_inputs()
    liquidity[1] = {**liquidity[1], "instrument_id": "ETH-PERP"}
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["status"] == "partial"
    assert out["liquidity"]["integrity_ok"] is False
    assert out["liquidity"]["rejected"]["identity_mismatch"] == 1
    assert out["liquidity"]["spread_ratio"] is None
    assert out["rule_supported"] is None


def test_liquidation_cascade_rejects_non_monotonic_availability_order():
    events, oi, liquidity = _cascade_inputs()
    liquidity[0] = {**liquidity[0], "available_at_ms": NOW-1000}
    liquidity[1] = {**liquidity[1], "available_at_ms": NOW-2000}
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["status"] == "partial"
    assert out["liquidity"]["rejected"]["ordering_error"] == 1
    assert out["liquidity"]["spread_ratio"] is None


def test_liquidation_cascade_rejects_liquidity_snapshot_gaps():
    events, oi, liquidity = _cascade_inputs()
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
        max_liquidity_snapshot_gap_ms=500,
    )
    assert out["status"] == "partial"
    assert out["liquidity"]["rejected"]["snapshot_gap"] > 0
    assert out["liquidity"]["integrity_ok"] is False
    assert out["liquidity"]["depth_ratio"] is None


def test_liquidation_cascade_rejects_too_short_liquidity_baseline_span():
    events, oi, liquidity = _cascade_inputs()
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
        min_liquidity_baseline_span_ms=10_000,
    )
    assert out["status"] == "partial"
    assert out["liquidity"]["rejected"]["baseline_insufficient"] == 1
    assert out["liquidity"]["spread_ratio"] is None


def test_advanced_runner_forwards_lesson14_baseline_policy():
    events, oi, liquidity = _cascade_inputs()
    out = run_advanced({
        "observed_at_ms": NOW,
        "bars": _ohlcv(),
        "expected_interval_ms": 60_000,
        "instrument_id": "BTC-PERP",
        "quote_currency": "USD",
        "liquidation_events": events,
        "open_interest": oi,
        "cascade_liquidity_snapshots": liquidity,
        "liquidation_feed_quality": {
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        "cascade_policy": {
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        "cascade_window_ms": 1000,
        "cascade_baseline_windows": 5,
        "cascade_min_oi_drop_pct": 5,
        "cascade_max_age_ms": 10_000,
        "cascade_min_liquidity_baseline_samples": 4,
    })
    assert out["status"] == "shadow_only"
    assert out["lessons"]["14"]["status"] == "partial"
    assert out["lessons"]["14"]["policy"]["min_liquidity_baseline_samples"] == 4
    assert out["lessons"]["14"]["score"] is None
    assert out["real_orders_enabled"] is False
    assert out["radar_mutation"] is False



def test_liquidation_sampled_feed_cannot_claim_market_wide_burst_even_if_capture_complete():
    events, oi, liquidity = _cascade_inputs()
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True,
            "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "available_at_ms": NOW-100,
            "source": "venue-liquidation",
            "is_sampled": True,
            "covers_all_market_liquidations": False,
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["status"] == "partial"
    assert out["liquidation_window"]["archive_capture_complete"] is True
    assert out["liquidation_window"]["source_feed_is_sampled"] is True
    assert out["liquidation_window"]["market_census_complete"] is False
    assert out["liquidation_window"]["feed_capture_complete"] is False
    assert out["rule_components"]["liquidation_burst"] is None
    assert out["rule_supported"] is None
    assert out["score"] is None


def _ohlcv():
    rows = []
    for i in range(4):
        start = NOW - (4-i)*60_000
        close = 100.0 + i
        rows.append({
            "open_time_ms": start, "close_time_ms": start+60_000,
            "open": close-0.5, "high": close+1.0,
            "low": close-1.0, "close": close, "volume": 10.0+i,
        })
    return rows


def test_data_integrity_reuses_canonical_normalizer_and_never_fills_gaps():
    out = analyze_data_integrity(
        _ohlcv(), observed_at_ms=NOW, expected_interval_ms=60_000,
        source_id="test-feed", instrument_id="BTC-USD",
    )
    assert out["status"] == "available"
    assert out["evidence_gate"] == "pass"
    assert out["coverage"]["accepted_count"] == 4
    assert out["synthetic_bars_created"] is False
    assert out["provider_authenticity_verified"] is False


def test_data_integrity_exposes_explicit_availability_metadata_without_inventing_it():
    missing = analyze_data_integrity(
        _ohlcv(), observed_at_ms=NOW, expected_interval_ms=60_000,
    )
    assert missing["observed_at_ms"] == NOW
    assert missing["available_at_ms"] is None
    assert missing["availability_metadata_status"] == "missing"

    declared = analyze_data_integrity(
        _ohlcv(), observed_at_ms=NOW, expected_interval_ms=60_000,
        available_at_ms=NOW-500,
    )
    assert declared["available_at_ms"] == NOW-500
    assert declared["availability_metadata_status"] == "declared_point_in_time"

    future = analyze_data_integrity(
        _ohlcv(), observed_at_ms=NOW, expected_interval_ms=60_000,
        available_at_ms=NOW+1,
    )
    assert future["available_at_ms"] == NOW+1
    assert future["availability_metadata_status"] == "invalid_or_future"
    assert future["normalization_gate"] == "pass"
    assert future["evidence_gate"] == "blocked"

    malformed = analyze_data_integrity(
        _ohlcv(), observed_at_ms=NOW, expected_interval_ms=60_000,
        available_at_ms=True,
    )
    assert malformed["available_at_ms"] is None
    assert malformed["availability_metadata_status"] == "invalid_or_future"
    assert malformed["evidence_gate"] == "blocked"


def test_data_integrity_propagates_gap_and_resampling_metadata():
    rows = _ohlcv()
    rows[2] = {**rows[2], "open_time_ms": rows[2]["open_time_ms"] + 60_000,
               "close_time_ms": rows[2]["close_time_ms"] + 60_000}
    out = analyze_data_integrity(
        rows, observed_at_ms=NOW, expected_interval_ms=60_000,
        target_interval_ms=120_000,
    )
    assert out["status"] == "partial"
    assert out["evidence_gate"] == "partial"
    assert out["score"] is None


def test_data_integrity_rejects_invalid_close_semantics_and_interval():
    assert analyze_data_integrity(
        _ohlcv(), observed_at_ms=NOW, expected_interval_ms=0
    )["status"] == "invalid_request"
    assert analyze_data_integrity(
        _ohlcv(), observed_at_ms=NOW, expected_interval_ms=60_000,
        close_time_semantics="unknown",
    )["status"] == "invalid_request"

def test_data_integrity_invalid_requested_resampling_blocks_combined_evidence_gate():
    out = analyze_data_integrity(
        _ohlcv(), observed_at_ms=NOW, expected_interval_ms=60_000,
        target_interval_ms=90_000,
    )
    assert out["status"] == "available"
    assert out["normalization_gate"] == "pass"
    assert out["resampling_requested"] is True
    assert out["resampling_status"] == "invalid_request"
    assert out["resampling_gate"] == "blocked"
    assert out["evidence_gate"] == "blocked"
    assert out["score"] is None


def test_data_integrity_requested_resampling_is_blocked_when_source_is_unusable():
    out = analyze_data_integrity(
        [], observed_at_ms=NOW, expected_interval_ms=60_000,
        target_interval_ms=300_000,
    )
    assert out["status"] == "insufficient_data"
    assert out["resampling_status"] == "blocked_source_normalization_unusable"
    assert out["resampling_gate"] == "blocked"
    assert out["evidence_gate"] == "blocked"


def test_data_integrity_reports_resampling_not_requested_without_false_failure():
    out = analyze_data_integrity(
        _ohlcv(), observed_at_ms=NOW, expected_interval_ms=60_000,
    )
    assert out["normalization_gate"] == "pass"
    assert out["resampling_requested"] is False
    assert out["resampling_status"] == "not_requested"
    assert out["resampling_gate"] == "not_requested"
    assert out["evidence_gate"] == "pass"


def test_data_integrity_propagates_partial_resampling_to_combined_gate():
    rows = _ohlcv()
    rows[2] = {**rows[2], "open_time_ms": rows[2]["open_time_ms"] + 60_000,
               "close_time_ms": rows[2]["close_time_ms"] + 60_000}
    out = analyze_data_integrity(
        rows, observed_at_ms=NOW, expected_interval_ms=60_000,
        target_interval_ms=120_000,
    )
    assert out["normalization_gate"] == "partial"
    assert out["resampling_gate"] == "partial"
    assert out["evidence_gate"] == "partial"
    assert out["score"] is None


def test_advanced_runner_propagates_explicit_lesson15_availability_timestamp():
    out = run_advanced({
        "observed_at_ms": NOW, "available_at_ms": NOW-500,
        "bars": _ohlcv(), "expected_interval_ms": 60_000,
    })
    lesson15 = out["lessons"]["15"]
    assert lesson15["observed_at_ms"] == NOW
    assert lesson15["available_at_ms"] == NOW-500
    assert lesson15["availability_metadata_status"] == "declared_point_in_time"


def test_advanced_runner_is_shadow_only_and_does_not_issue_final_decision():
    out = run_advanced({
        "observed_at_ms": NOW, "bars": _ohlcv(), "expected_interval_ms": 60_000,
    })
    assert out["status"] == "shadow_only"
    assert out["read_only"] is True
    assert out["real_orders_enabled"] is False
    assert out["radar_mutation"] is False
    assert out["score_1_to_10"] is None
    assert out["verdict"] == "NOT_EVALUATED"
    assert set(out["lessons"]) == {"11", "12", "13", "14", "15"}


def test_capital_flow_ignores_events_outside_configured_rolling_window():
    old_flow = {
        "timestamp_ms": NOW-3*86_400_000,
        "available_at_ms": NOW-100,
        "instrument_id": "BTC", "direction": "inflow", "amount": 1000,
        "unit": "BTC", "source": "exchange-labels", "event_id": "old-event",
    }
    out = analyze_liquidity_stress_and_capital_flow(
        [], [old_flow], observed_at_ms=NOW, instrument_id="BTC",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
        flow_window_ms=86_400_000, max_age_ms=5000,
    )
    assert out["capital_flow"]["status"] == "insufficient_data"
    assert out["capital_flow"]["groups"] == []
    assert out["capital_flow"]["rejected"]["out_of_window"] == 1


def test_capital_flow_without_event_id_is_partial_not_complete():
    flow = {
        "timestamp_ms": NOW-1000, "available_at_ms": NOW-900,
        "instrument_id": "BTC", "direction": "inflow", "amount": 5,
        "unit": "BTC", "source": "exchange-labels",
    }
    out = analyze_liquidity_stress_and_capital_flow(
        [], [flow], observed_at_ms=NOW, instrument_id="BTC",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
    )
    assert out["capital_flow"]["status"] == "partial"
    assert out["capital_flow"]["rejected"]["missing_event_id"] == 1
    assert out["capital_flow"]["groups"][0]["net_flow"] == 5


def test_capital_flow_rejects_availability_before_event_time():
    flow = {
        "timestamp_ms": NOW-1000, "available_at_ms": NOW-2000,
        "instrument_id": "BTC", "direction": "inflow", "amount": 5,
        "unit": "BTC", "source": "exchange-labels", "event_id": "bad-time",
    }
    out = analyze_liquidity_stress_and_capital_flow(
        [], [flow], observed_at_ms=NOW, instrument_id="BTC",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
    )
    assert out["capital_flow"]["status"] == "insufficient_data"
    assert out["capital_flow"]["rejected"]["invalid"] == 1


def test_liquidation_cascade_requires_event_ids_and_matching_feed_source():
    events, oi, liquidity = _cascade_inputs()
    events[0] = {key: value for key, value in events[0].items() if key != "event_id"}
    events[1] = {**events[1], "source": "different-provider"}
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["status"] == "partial"
    assert out["liquidation_window"]["feed_complete"] is False
    assert out["liquidation_window"]["rejected"]["missing_event_id"] == 1
    assert out["liquidation_window"]["rejected"]["source_mismatch"] == 1
    assert out["cascade_hypothesis"] == "unknown_insufficient_cross_source_evidence"


def test_liquidation_cascade_does_not_compare_oi_outside_declared_lookback():
    events, oi, liquidity = _cascade_inputs()
    oi[0] = {**oi[0], "timestamp_ms": NOW-60_000, "available_at_ms": NOW-59_000}
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW-6000, "coverage_end_ms": NOW,
            "is_sampled": False, "covers_all_market_liquidations": True,
            "available_at_ms": NOW-100, "source": "venue-liquidation",
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["open_interest"]["sample_count"] == 1
    assert out["open_interest"]["change_pct"] is None
    assert out["status"] == "partial"


def test_liquidity_snapshots_reject_availability_before_snapshot_time():
    snapshots = _liquidity_snapshots()
    snapshots[0] = {**snapshots[0], "available_at_ms": snapshots[0]["timestamp_ms"]-1}
    out = analyze_liquidity_stress_and_capital_flow(
        snapshots, [], observed_at_ms=NOW, instrument_id="BTC-PERP",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.6},
        baseline_window=4, min_baseline_samples=3, max_age_ms=20_000,
    )
    assert out["liquidity_stress"]["status"] == "partial"
    assert out["liquidity_stress"]["rejected"]["invalid"] == 1


def test_correlation_rejects_observations_available_before_their_timestamp():
    asset, benchmark = _returns()
    asset[-1]["available_at_ms"] = asset[-1]["timestamp_ms"] - 1
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        windows=(20,), min_samples=20,
    )
    assert out["status"] == "stale_latest_observation"
    assert out["asset_rejected"]["invalid"] == 1
    assert out["sample_count"] == 39
    assert out["correlation"] is None


def test_correlation_computes_negative_beta_for_inverse_returns():
    asset, benchmark = _returns()
    for row, bench in zip(asset, benchmark):
        row["return_value"] = -2.0 * bench["return_value"] + 0.0001
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        windows=(20,), min_samples=20,
    )
    assert out["status"] == "available"
    assert out["correlation"] < -0.999999
    assert abs(out["beta"] + 2.0) < 1e-8


def test_correlation_future_rows_are_excluded_and_mark_result_partial():
    asset, benchmark = _returns()
    asset.append({
        "timestamp_ms": NOW + 86_400_000,
        "available_at_ms": NOW + 86_400_000,
        "return_value": 0.25,
    })
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        windows=(20,), min_samples=20,
    )
    assert out["status"] == "partial"
    assert out["asset_rejected"]["future"] == 1
    assert out["sample_count"] == 40
    assert out["correlation"] > 0.999999


def test_correlation_duplicate_or_out_of_order_timestamp_fails_closed():
    asset, benchmark = _returns()
    asset[10]["timestamp_ms"] = asset[9]["timestamp_ms"]
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "return_timestamps_must_be_strictly_increasing"
    assert out["correlation"] is None
    assert out["beta"] is None


def test_correlation_stale_latest_common_observation_returns_no_metrics():
    asset, benchmark = _returns(stale_latest=True)
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        max_age_ms=86_400_000,
    )
    assert out["status"] == "stale_latest_observation"
    assert out["sample_count"] == 40
    assert out["correlation"] is None
    assert out["beta"] is None


def test_correlation_requires_minimum_samples_and_valid_rolling_windows():
    asset, benchmark = _returns(5)
    insufficient = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        windows=(20,), min_samples=20,
    )
    assert insufficient["status"] == "insufficient_data"
    assert insufficient["sample_count"] == 5
    duplicate_windows = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=_metadata()["benchmark"],
        windows=(20, 20), min_samples=20,
    )
    assert duplicate_windows["status"] == "invalid_request"


def test_correlation_rejects_return_unit_mismatch():
    asset, benchmark = _returns()
    bad_benchmark = {**_metadata()["benchmark"], "return_unit": "simple_return"}
    out = analyze_market_correlation(
        asset, benchmark, observed_at_ms=NOW,
        asset_metadata=_metadata()["asset"],
        benchmark_metadata=bad_benchmark,
    )
    assert out["status"] == "incompatible_market_metadata"
    assert out["correlation"] is None


def test_full_genesis_runner_routes_lesson11_into_advanced_read_only_sidecar():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    asset, benchmark = _returns()
    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "advanced_payload": {
            "asset_returns": asset,
            "benchmark_returns": benchmark,
            "correlation_metadata": _metadata(),
            "correlation_windows": (20, 30),
            "correlation_min_samples": 20,
            "correlation_max_age_ms": 86_400_000,
        },
    })
    lesson = out["lesson_11_to_15"]["lessons"]["11"]
    assert lesson["status"] == "available"
    assert lesson["correlation"] > 0.999999
    assert abs(lesson["beta"] - 2.0) < 1e-8
    assert lesson["score"] is None
    assert lesson["causality_claimed"] is False
    assert lesson["independence_claimed"] is False
    assert out["status"] == "shadow_only"
    assert out["read_only"] is True
    assert out["real_orders_enabled"] is False
    assert out["affects_radar_membership"] is False
    assert out["affects_radar_order"] is False
    assert out["affects_radar_rank"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_regime_synchronization_rejects_negative_and_inconsistent_breadth_counts():
    negative = {**_breadth(), "advancers": -1, "decliners": 101, "unchanged": 0}
    inconsistent = {**_breadth(), "advancers": 75, "decliners": 20, "unchanged": 0}
    for breadth in (negative, inconsistent):
        out = synthesize_market_regime(
            _structure(), _volatility(), breadth, observed_at_ms=NOW
        )
        assert out["market_regime"] == "unknown"
        assert out["status"] == "partial"
        assert out["component_statuses"]["breadth"]["available"] is False
        assert out["score"] is None


def test_regime_synchronization_rejects_bool_and_fractional_breadth_counts():
    for field, value in (("advancers", True), ("decliners", 2.5)):
        breadth = {**_breadth(), field: value}
        out = synthesize_market_regime(
            _structure(), _volatility(), breadth, observed_at_ms=NOW
        )
        assert out["market_regime"] == "unknown"
        assert out["component_statuses"]["breadth"]["available"] is False


def test_regime_synchronization_requires_complete_point_in_time_universe():
    breadth = {**_breadth(), "universe_is_point_in_time": False}
    out = synthesize_market_regime(
        _structure(), _volatility(), breadth, observed_at_ms=NOW
    )
    assert out["market_regime"] == "unknown"
    assert out["component_statuses"]["breadth"]["reason"] == (
        "breadth_universe_incomplete_or_not_point_in_time"
    )


def test_regime_synchronization_rejects_stale_future_and_unverified_structure():
    stale = {**_structure(), "observation_time_ms": NOW-86_400_001}
    future = {**_structure(), "observation_time_ms": NOW+1}
    unsafe = {**_structure(), "lookahead_safe": False}
    for structure in (stale, future, unsafe):
        out = synthesize_market_regime(
            structure, _volatility(), _breadth(), observed_at_ms=NOW
        )
        assert out["market_regime"] == "unknown"
        assert out["score"] is None


def test_regime_synchronization_requires_valid_volatility_time_integrity():
    bad_quality = {
        **_volatility(),
        "quality": {
            "observed_at_ms": NOW-1000,
            "timestamps_strictly_increasing": True,
            "interval_spacing_verified": False,
        },
    }
    out = synthesize_market_regime(
        _structure(), bad_quality, _breadth(), observed_at_ms=NOW
    )
    assert out["status"] == "partial"
    assert out["market_regime"] == "aligned_bullish"
    assert out["volatility_regime"] == "unknown"
    assert out["volatility_is_directional_vote"] is False


def test_volatility_and_correlation_context_cannot_change_directional_alignment():
    baseline = synthesize_market_regime(
        _structure(), _volatility(), _breadth(), observed_at_ms=NOW
    )
    high_vol = synthesize_market_regime(
        _structure(), {**_volatility(), "regime": "high"}, _breadth(),
        observed_at_ms=NOW,
    )
    contrary_correlation = synthesize_market_regime(
        _structure(), _volatility(), _breadth(), observed_at_ms=NOW,
        correlation_evidence={"status": "available", "direction": "bearish"},
    )
    assert baseline["market_regime"] == "aligned_bullish"
    assert high_vol["market_regime"] == baseline["market_regime"]
    assert contrary_correlation["market_regime"] == baseline["market_regime"]
    assert contrary_correlation["correlation_context_is_directional_vote"] is False
    assert contrary_correlation["correlation_context_score_contribution"] is None


def test_regime_synchronization_invalid_request_never_emits_score():
    out = synthesize_market_regime(
        _structure(), _volatility(), _breadth(),
        observed_at_ms=True,
    )
    assert out["status"] == "invalid_request"
    assert out["market_regime"] == "unknown"
    assert out["score"] is None
    assert out["directional_vote"] is False


def test_advanced_runner_routes_lesson12_without_order_or_radar_side_effects():
    out = run_advanced({
        "observed_at_ms": NOW,
        "structure_evidence": _structure(),
        "volatility_evidence": _volatility(),
        "breadth_evidence": _breadth(),
    })
    lesson = out["lessons"]["12"]
    assert lesson["status"] == "available"
    assert lesson["market_regime"] == "aligned_bullish"
    assert lesson["source_lessons"] == [5, 6, 10, 11]
    assert lesson["score"] is None
    assert lesson["directional_vote"] is False
    assert out["status"] == "shadow_only"
    assert out["read_only"] is True
    assert out["real_orders_enabled"] is False
    assert out["radar_mutation"] is False
    assert out["candidate_membership_mutation"] is False
    assert out["candidate_order_mutation"] is False
    assert out["candidate_rank_mutation"] is False


def test_full_genesis_runner_exposes_lesson12_in_the_read_only_candidate_sidecar():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "advanced_payload": {
            "structure_evidence": _structure(),
            "volatility_evidence": _volatility(),
            "breadth_evidence": _breadth(),
            "max_evidence_age_ms": 86_400_000,
        },
    })
    lesson = out["lesson_11_to_15"]["lessons"]["12"]
    assert lesson["status"] == "available"
    assert lesson["market_regime"] == "aligned_bullish"
    assert lesson["score"] is None
    assert lesson["directional_vote"] is False
    assert lesson["is_aggregation_not_independent_signal"] is True
    assert out["mode"] == "SHADOW_ONLY"
    assert out["read_only"] is True
    assert out["real_orders_enabled"] is False
    assert out["affects_radar_membership"] is False
    assert out["affects_radar_order"] is False
    assert out["affects_radar_rank"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def _flow_event(*, event_id, source="provider-a", amount=5, timestamp_ms=None,
                available_at_ms=None, direction="inflow", unit="BTC"):
    stamp = NOW-60_000 if timestamp_ms is None else timestamp_ms
    available = stamp+100 if available_at_ms is None else available_at_ms
    return {
        "timestamp_ms": stamp, "available_at_ms": available,
        "instrument_id": "BTC", "direction": direction, "amount": amount,
        "unit": unit, "source": source, "event_id": event_id,
    }


def test_lesson13_flow_age_is_independent_from_short_lived_book_snapshot_age():
    flow = _flow_event(event_id="older-transfer", timestamp_ms=NOW-20*60_000,
                       available_at_ms=NOW-19*60_000)
    out = analyze_liquidity_stress_and_capital_flow(
        [], [flow], observed_at_ms=NOW, instrument_id="BTC",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
        max_age_ms=10_000, flow_window_ms=3_600_000,
        flow_max_age_ms=3_600_000,
    )
    assert out["capital_flow"]["status"] == "available"
    assert out["capital_flow"]["groups"][0]["event_count"] == 1
    assert out["capital_flow"]["groups"][0]["latest_available_at_ms"] == NOW-19*60_000
    assert out["stress_policy"]["flow_max_age_ms"] == 3_600_000


def test_lesson13_event_ids_are_scoped_to_provider_source():
    flows = [
        _flow_event(event_id="reused-id", source="provider-a", amount=5),
        _flow_event(event_id="reused-id", source="provider-b", amount=7),
    ]
    out = analyze_liquidity_stress_and_capital_flow(
        [], flows, observed_at_ms=NOW, instrument_id="BTC",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
    )
    assert out["capital_flow"]["status"] == "available"
    assert {(row["source"], row["inflow"]) for row in out["capital_flow"]["groups"]} == {
        ("provider-a", 5), ("provider-b", 7)
    }


def test_lesson13_exact_duplicates_and_out_of_window_rows_do_not_poison_current_window():
    current = _flow_event(event_id="current")
    duplicate = dict(current)
    old = _flow_event(event_id="older", timestamp_ms=NOW-2*86_400_000,
                      available_at_ms=NOW-60_000)
    out = analyze_liquidity_stress_and_capital_flow(
        [], [current, duplicate, old], observed_at_ms=NOW, instrument_id="BTC",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
        flow_window_ms=3_600_000, flow_max_age_ms=3*86_400_000,
    )
    assert out["capital_flow"]["status"] == "available"
    assert out["capital_flow"]["groups"][0]["event_count"] == 1
    assert out["capital_flow"]["rejected"]["duplicate"] == 1
    assert out["capital_flow"]["rejected"]["out_of_window"] == 1


def test_lesson13_conflicting_duplicate_is_excluded_and_marks_flow_partial():
    first = _flow_event(event_id="conflict", amount=5)
    conflict = {**first, "amount": 9}
    out = analyze_liquidity_stress_and_capital_flow(
        [], [first, conflict], observed_at_ms=NOW, instrument_id="BTC",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
    )
    assert out["capital_flow"]["status"] == "partial"
    assert out["capital_flow"]["groups"] == []
    assert out["capital_flow"]["rejected"]["conflicting_duplicate"] == 1


def test_lesson13_liquidity_gap_resets_baseline_and_persistence():
    rows = []
    groups = [(NOW-20_000, [100, 100, 100]), (NOW-7_000, [100, 100, 100, 30, 25])]
    for start, depths in groups:
        for i, depth in enumerate(depths):
            stamp = start+i*1000
            stressed = depth < 50
            rows.append({
                "timestamp_ms": stamp, "available_at_ms": stamp+10,
                "instrument_id": "BTC-PERP", "quote_currency": "USD",
                "depth_levels": 10, "spread_bps": 3.0 if stressed else 1.0,
                "bid_depth_quote": depth/2, "ask_depth_quote": depth/2,
            })
    out = analyze_liquidity_stress_and_capital_flow(
        rows, [], observed_at_ms=NOW, instrument_id="BTC-PERP",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.6},
        baseline_window=3, min_baseline_samples=3, persistence_count=2,
        max_age_ms=30_000, max_snapshot_gap_ms=2_000,
    )
    assert out["liquidity_stress"]["sequence_gap_count"] == 1
    assert out["liquidity_stress"]["baseline_samples"] == 3
    assert out["liquidity_stress"]["persistence_observations"] == 2
    assert out["liquidity_stress"]["rule_result"] == "stress_persistent_by_configured_rule"
    assert out["liquidity_stress"]["status"] == "partial"


def test_lesson13_rejects_non_monotonic_availability_for_liquidity_snapshots():
    rows = _liquidity_snapshots()
    rows[0]["available_at_ms"] = rows[0]["timestamp_ms"]+2_000
    rows[1]["available_at_ms"] = rows[1]["timestamp_ms"]+100
    out = analyze_liquidity_stress_and_capital_flow(
        rows, [], observed_at_ms=NOW, instrument_id="BTC-PERP",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
        baseline_window=4, min_baseline_samples=3, max_age_ms=20_000,
    )
    assert out["status"] == "invalid_data"
    assert out["liquidity_stress"] is None
    assert out["reason"] == "liquidity_snapshot_timestamps_or_availability_must_increase"


def test_lesson13_rejects_baseline_minimum_larger_than_window():
    out = analyze_liquidity_stress_and_capital_flow(
        _liquidity_snapshots(), [], observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
        baseline_window=3, min_baseline_samples=4,
    )
    assert out["status"] == "invalid_request"
    assert out["liquidity_stress"] is None


def test_lesson13_rejects_overflowed_bid_ask_total_depth():
    row = {
        "timestamp_ms": NOW-1000, "available_at_ms": NOW-900,
        "instrument_id": "BTC-PERP", "quote_currency": "USD",
        "depth_levels": 10, "spread_bps": 1.0,
        "bid_depth_quote": 1e308, "ask_depth_quote": 1e308,
    }
    out = analyze_liquidity_stress_and_capital_flow(
        [row], [], observed_at_ms=NOW, instrument_id="BTC-PERP",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.5},
    )
    assert out["status"] == "partial"
    assert out["liquidity_stress"]["status"] == "partial"
    assert out["liquidity_stress"]["rejected"]["invalid"] == 1
    assert "latest" not in out["liquidity_stress"]


def _bookdepth_rows(n=5, *, start_ms=None):
    start = NOW-10_000 if start_ms is None else start_ms
    totals = [200.0, 198.0, 202.0, 60.0, 50.0][:n]
    rows = []
    for i, total in enumerate(totals):
        stamp = start+i*1000
        for percentage in (-1.0, 1.0):
            notional = total/2
            rows.append({
                "timestamp": str(stamp), "percentage": percentage,
                "depth": notional/100, "notional": notional,
            })
    return rows


def test_lesson13_bookdepth_band_replay_reports_depth_only_and_never_fabricates_spread():
    out = analyze_binance_bookdepth_depth_stress(
        _bookdepth_rows(), observed_at_ms=NOW, instrument_id="BTCUSDT",
        quote_currency="USDT", source_id="binance-vision:BTCUSDT:bookDepth:unit-fixture",
        archive_available_at_ms=NOW-100, baseline_window=3,
        min_baseline_samples=3, persistence_count=2, depth_ratio_max=0.6,
        max_age_ms=60_000, max_gap_ms=2_000,
    )
    assert out["status"] == "available"
    assert out["depth_snapshot_count"] == 5
    assert out["evaluation_count"] == 2
    assert out["latest"]["depth_ratio"] < 0.6
    assert out["rule_result"] == "depth_stress_persistent_by_configured_rule"
    assert out["spread_bps"] is None
    assert out["spread_status"] == "not_present_in_binance_bookdepth_archive"
    assert out["combined_spread_depth_stress"] == "unknown"
    assert out["score"] is None
    assert out["directional_vote"] is False


def test_lesson13_bookdepth_fails_closed_when_archive_not_yet_available():
    available = NOW-100
    out = analyze_binance_bookdepth_depth_stress(
        _bookdepth_rows(), observed_at_ms=available-1,
        instrument_id="BTCUSDT", quote_currency="USDT",
        source_id="archive-fixture", archive_available_at_ms=available,
        baseline_window=3, min_baseline_samples=3, max_age_ms=60_000,
    )
    assert out["status"] == "invalid_request"
    assert out["spread_bps"] is None
    assert out["score"] is None


def test_lesson13_bookdepth_detects_missing_or_duplicate_side_band():
    rows = _bookdepth_rows()
    missing_side = [row for row in rows if not (
        row["timestamp"] == rows[0]["timestamp"] and row["percentage"] == 1.0
    )]
    out = analyze_binance_bookdepth_depth_stress(
        missing_side, observed_at_ms=NOW, instrument_id="BTCUSDT",
        quote_currency="USDT", source_id="archive-fixture",
        archive_available_at_ms=NOW-100, baseline_window=3,
        min_baseline_samples=3, max_age_ms=60_000,
    )
    assert out["status"] == "partial"
    assert out["rejected"]["missing_band_pair"] == 1

    duplicated = rows+[dict(rows[0])]
    dup_out = analyze_binance_bookdepth_depth_stress(
        duplicated, observed_at_ms=NOW, instrument_id="BTCUSDT",
        quote_currency="USDT", source_id="archive-fixture",
        archive_available_at_ms=NOW-100, baseline_window=3,
        min_baseline_samples=3, max_age_ms=60_000,
    )
    assert dup_out["rejected"]["duplicate_band"] == 1
    assert dup_out["status"] == "partial"


def test_advanced_runner_routes_lesson13_bookdepth_without_side_effects():
    out = run_advanced({
        "observed_at_ms": NOW, "instrument_id": "BTCUSDT",
        "quote_currency": "USDT", "bookdepth_rows": _bookdepth_rows(),
        "bookdepth_source_id": "binance-vision:BTCUSDT:bookDepth:fixture",
        "bookdepth_archive_available_at_ms": NOW-100,
        "bookdepth_baseline_window": 3, "bookdepth_min_baseline_samples": 3,
        "bookdepth_persistence_count": 2, "bookdepth_max_age_ms": 60_000,
        "bookdepth_max_gap_ms": 2_000,
    })
    lesson = out["lessons"]["13"]
    assert lesson["book_depth_archive"]["status"] == "available"
    assert lesson["book_depth_archive"]["spread_bps"] is None
    assert lesson["score"] is None
    assert out["status"] == "shadow_only"
    assert out["read_only"] is True
    assert out["real_orders_enabled"] is False
    assert out["radar_mutation"] is False


def test_liquidation_cascade_requires_event_feed_coverage_through_observed_cutoff():
    events, oi, liquidity = _cascade_inputs()
    quality = {
        "is_complete": True, "coverage_start_ms": NOW - 6_000,
        "available_at_ms": NOW - 100, "source": "venue-liquidation",
        "is_sampled": False, "covers_all_market_liquidations": True,
    }
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality=quality,
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1_000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
    )
    assert out["status"] == "partial"
    assert out["liquidation_window"]["archive_capture_complete"] is False
    assert out["liquidation_window"]["feed_capture_complete"] is False
    assert out["rule_supported"] is None



def test_liquidation_cascade_excludes_current_window_snapshots_from_liquidity_baseline():
    events, oi, liquidity = _cascade_inputs()
    # These stressed snapshots are within the current liquidation window.
    # They must not contaminate the historical spread/depth baseline.
    liquidity.extend([
        {
            "timestamp_ms": NOW - 800, "available_at_ms": NOW - 790,
            "instrument_id": "BTC-PERP", "quote_currency": "USD",
            "spread_bps": 3.0, "depth_quote": 30.0,
        },
        {
            "timestamp_ms": NOW - 700, "available_at_ms": NOW - 690,
            "instrument_id": "BTC-PERP", "quote_currency": "USD",
            "spread_bps": 3.0, "depth_quote": 30.0,
        },
    ])
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW - 6_000,
            "coverage_end_ms": NOW, "available_at_ms": NOW - 100,
            "source": "venue-liquidation", "is_sampled": False,
            "covers_all_market_liquidations": True,
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1_000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
        min_liquidity_baseline_samples=3,
        min_liquidity_baseline_span_ms=1_000,
        max_liquidity_snapshot_gap_ms=1_500,
    )
    assert out["status"] == "available"
    assert out["liquidity"]["baseline_sample_count"] == 3
    assert out["liquidity"]["spread_ratio"] == 3.0
    assert out["liquidity"]["depth_ratio"] == 0.3
    assert out["rule_supported"] is True


def test_lesson13_rejects_overflowed_and_underflowed_liquidity_ratios():
    for metric in ("spread", "depth"):
        rows = []
        for index in range(4):
            current = index == 3
            if metric == "spread":
                spread = 1e308 if current else 1e-308
                depth = 100.0
            else:
                spread = 1.0
                depth = 1e308 if current else 1e-308
            stamp = NOW - (4 - index) * 1_000
            rows.append({
                "timestamp_ms": stamp, "available_at_ms": stamp,
                "instrument_id": "BTC-PERP", "quote_currency": "USD",
                "depth_levels": 10, "spread_bps": spread,
                "bid_depth_quote": depth / 2, "ask_depth_quote": depth / 2,
            })
        out = analyze_liquidity_stress_and_capital_flow(
            rows, [], observed_at_ms=NOW, instrument_id="BTC-PERP",
            quote_currency="USD", depth_levels=10,
            stress_policy={"spread_ratio_min": 2.0, "depth_ratio_max": 0.6},
            baseline_window=3, min_baseline_samples=3, persistence_count=1,
            max_age_ms=10_000,
        )
        assert out["status"] == "partial"
        assert out["liquidity_stress"]["status"] == "partial"
        assert out["liquidity_stress"]["rejected"]["invalid"] >= 1
        assert "latest" not in out["liquidity_stress"]
        assert out["score"] is None


def test_lesson13_bookdepth_rejects_overflowed_depth_ratio_and_resets_baseline():
    rows = []
    for index, total in enumerate((1e-308, 1e-308, 1e-308, 1e308)):
        stamp = str(NOW - (4 - index) * 1_000)
        for percentage in (-1.0, 1.0):
            notional = total / 2
            rows.append({
                "timestamp": stamp, "percentage": percentage,
                "depth": notional / 100, "notional": notional,
            })
    out = analyze_binance_bookdepth_depth_stress(
        rows, observed_at_ms=NOW, instrument_id="BTCUSDT",
        quote_currency="USDT", source_id="binance-vision:BTCUSDT:bookDepth:overflow",
        archive_available_at_ms=NOW - 100, baseline_window=3,
        min_baseline_samples=3, persistence_count=1, depth_ratio_max=0.6,
        max_age_ms=60_000, max_gap_ms=2_000,
    )
    assert out["status"] == "partial"
    assert out["evaluation_count"] == 0
    assert out["latest"] is None
    assert out["rejected"]["invalid"] == 1
    assert out["rule_result"] == "unknown_insufficient_baseline"
    assert out["score"] is None
    assert out["directional_vote"] is False


def test_liquidation_cascade_rejects_underflowed_current_depth_ratio():
    events, oi, liquidity = _cascade_inputs()
    for row in liquidity[:-1]:
        row["depth_quote"] = 1e308
    liquidity[-1]["depth_quote"] = 1e-308
    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=NOW,
        instrument_id="BTC-PERP", quote_currency="USD",
        event_feed_quality={
            "is_complete": True, "coverage_start_ms": NOW - 6_000,
            "coverage_end_ms": NOW, "available_at_ms": NOW - 100,
            "source": "venue-liquidation", "is_sampled": False,
            "covers_all_market_liquidations": True,
        },
        cascade_policy={
            "liquidation_robust_z_min": 3,
            "spread_ratio_min": 2, "depth_ratio_max": 0.5,
        },
        window_ms=1_000, baseline_windows=5,
        min_oi_drop_pct=5, max_age_ms=10_000,
        min_liquidity_baseline_samples=3,
        min_liquidity_baseline_span_ms=1_000,
        max_liquidity_snapshot_gap_ms=1_500,
    )
    assert out["status"] == "partial"
    assert out["liquidity"]["rejected"]["invalid"] == 1
    assert out["liquidity"]["integrity_ok"] is False
    assert out["liquidity"]["depth_ratio"] is None
    assert out["rule_supported"] is None
    assert out["score"] is None


def test_lesson13_liquidity_gap_with_short_new_segment_does_not_reuse_old_latest():
    rows = []
    groups = [(NOW - 20_000, [100, 100, 100, 100]), (NOW - 5_000, [20, 10])]
    for start, depths in groups:
        for index, depth in enumerate(depths):
            stamp = start + index * 1_000
            stressed = depth < 50
            rows.append({
                "timestamp_ms": stamp, "available_at_ms": stamp + 10,
                "instrument_id": "BTC-PERP", "quote_currency": "USD",
                "depth_levels": 10, "spread_bps": 3.0 if stressed else 1.0,
                "bid_depth_quote": depth / 2, "ask_depth_quote": depth / 2,
            })
    out = analyze_liquidity_stress_and_capital_flow(
        rows, [], observed_at_ms=NOW, instrument_id="BTC-PERP",
        quote_currency="USD", depth_levels=10,
        stress_policy={"spread_ratio_min": 2, "depth_ratio_max": 0.6},
        baseline_window=3, min_baseline_samples=3, persistence_count=2,
        max_age_ms=30_000, max_snapshot_gap_ms=2_000,
    )
    assert out["status"] == "partial"
    assert out["liquidity_stress"]["status"] == "partial"
    assert out["liquidity_stress"]["sequence_gap_count"] == 1
    assert "latest" not in out["liquidity_stress"]


def test_lesson13_bookdepth_gap_with_short_new_segment_does_not_reuse_old_latest():
    rows = []
    groups = [(NOW - 20_000, [200, 200, 200, 200]), (NOW - 5_000, [40, 30])]
    for start, totals in groups:
        for index, total in enumerate(totals):
            stamp = str(start + index * 1_000)
            for percentage in (-1.0, 1.0):
                notional = total / 2
                rows.append({
                    "timestamp": stamp, "percentage": percentage,
                    "depth": notional / 100, "notional": notional,
                })
    out = analyze_binance_bookdepth_depth_stress(
        rows, observed_at_ms=NOW, instrument_id="BTCUSDT",
        quote_currency="USDT", source_id="binance-vision:BTCUSDT:bookDepth:gap",
        archive_available_at_ms=NOW - 100, baseline_window=3,
        min_baseline_samples=3, persistence_count=2, depth_ratio_max=0.6,
        max_age_ms=60_000, max_gap_ms=2_000,
    )
    assert out["status"] == "partial"
    assert out["sequence_gap_count"] == 1
    assert out["evaluation_count"] == 0
    assert out["latest"] is None
    assert out["rule_result"] == "unknown_insufficient_baseline"


def test_advanced_runner_treats_omitted_lesson13_feeds_as_insufficient_data():
    out = run_advanced({
        "observed_at_ms": NOW,
        "instrument_id": "SOLUSDT",
        "quote_currency": "USDT",
        "depth_levels": 20,
        "liquidity_stress_policy": {
            "spread_ratio_min": 2.0, "depth_ratio_max": 0.5,
        },
        "bars": _ohlcv(),
        "expected_interval_ms": 60_000,
    })
    lesson13 = out["lessons"]["13"]
    assert lesson13["status"] == "insufficient_data"
    assert lesson13["liquidity_stress"]["status"] == "insufficient_baseline"
    assert lesson13["capital_flow"]["status"] == "insufficient_data"
    assert lesson13["score"] is None
