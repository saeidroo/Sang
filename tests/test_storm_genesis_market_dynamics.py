import hashlib
import math
import json

from backend.learning.storm_genesis_market_dynamics import (
    evaluate_previous_day_candle_learning, train_previous_day_candle_rules,
    _lesson26_training_fingerprint,
    analyze_volatility_clustering, analyze_cross_sectional_strength,
    analyze_candidate_exposure_risk, coordinate_lessons_1_to_29, run_lessons_26_to_30,
)

NOW = 1_800_000_000_000


def _trained_rule(rule_id, expected="neutral", mean=0.0):
    return {
        "rule_id": rule_id,
        "rule_status": "trained_no_material_edge" if expected == "neutral" else "trained",
        "training_sample_count": 5, "min_samples": 2,
        "mean_net_return_bps": mean, "median_net_return_bps": mean,
        "positive_rate": 0.6, "expected_direction": expected,
        "all_in_cost_bps": 10.0, "min_edge_bps": 2.0,
        **({"max_body_to_range": 0.1} if rule_id == "doji" else {}),
    }


def _training():
    day = 86_400_000
    day_open = (NOW // day) * day
    first_daily_open = day_open - 2 * day
    training_last_open = first_daily_open - day
    training_first = training_last_open - 9 * day
    training_last_close = first_daily_open - 1
    rules = [
        _trained_rule("doji", "neutral"),
        _trained_rule("bullish_engulfing", "bullish", 12.0),
        _trained_rule("bearish_engulfing", "bearish", -8.0),
    ]
    evidence_ids = [f"training:{index}" for index in range(10)]
    manifest = {
        "instrument_id": "BTCUSDT", "source_id": "training-v2",
        "training_cutoff_ms": training_last_close,
        "training_evidence_ids": evidence_ids, "trained_rules": rules,
        "all_in_cost_bps": 10.0, "min_edge_bps": 2.0, "min_samples": 2,
    }
    fingerprint = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        "status": "available", "source_id": "training-v2",
        "instrument_id": "BTCUSDT",
        "training_cutoff_ms": training_last_close,
        "available_at_ms": training_last_close,
        "training_first_open_time_ms": training_first,
        "training_last_open_time_ms": training_last_open,
        "training_last_close_time_ms": training_last_close,
        "training_bar_count": 10,
        "training_evidence_ids": evidence_ids,
        "trained_rules": rules,
        "trained_rule_ids": [rule["rule_id"] for rule in rules],
        "all_in_cost_bps": 10.0, "min_edge_bps": 2.0, "min_samples": 2,
        "training_fingerprint_sha256": fingerprint,
    }


def _daily():
    day = 86_400_000
    day_open = (NOW // day) * day
    first_open = day_open - 2 * day
    second_open = day_open - day
    return {
        "status": "available", "source_id": "daily-feed", "instrument_id": "BTCUSDT",
        "available_at_ms": NOW - 100, "as_of_ms": NOW - 100,
        "timezone": "UTC", "interval_ms": day,
        "max_bar_age_ms": 2 * day, "fully_closed": True,
        "bars": [
            {"evidence_id": "daily:1", "open_time_ms": first_open,
             "close_time_ms": first_open + day - 1,
             "available_at_ms": first_open + day + 500,
             "open": 100, "high": 103, "low": 99, "close": 102},
            {"evidence_id": "daily:2", "open_time_ms": second_open,
             "close_time_ms": second_open + day - 1,
             "available_at_ms": second_open + day + 500,
             "open": 102, "high": 104, "low": 100, "close": 101},
        ],
    }


def test_lesson26_requires_training_and_closed_daily_bars():
    out=evaluate_previous_day_candle_learning(_training(),_daily(),observed_at_ms=NOW)
    assert out["status"]=="available" and out["trained_rule_count"]==3
    assert out["pattern_profitability_inferred"] is False
    assert out["pattern_match_count"] == 0
    assert out["stance"] == "unknown"
    assert out["abstained"] is True
    assert out["abstain_reason"] == "no_pattern_match_on_latest_closed_candle"
    bad=_daily(); bad["bars"][0]["close_time_ms"]=NOW+1
    assert evaluate_previous_day_candle_learning(_training(),bad,observed_at_ms=NOW)["status"]=="invalid_data"


def test_lesson26_rejects_data_available_after_historical_as_of():
    daily = _daily()
    daily["bars"][-1]["available_at_ms"] = daily["as_of_ms"] + 1
    out = evaluate_previous_day_candle_learning(
        _training(), daily, observed_at_ms=NOW
    )
    assert out["status"] == "invalid_data"


def test_lesson26_rejects_training_published_after_historical_as_of():
    daily = _daily()
    training = _training()
    training["available_at_ms"] = daily["as_of_ms"] + 1
    out = evaluate_previous_day_candle_learning(
        training, daily, observed_at_ms=NOW
    )
    assert out["status"] == "invalid_data"


def test_lesson26_rejects_daily_gap_and_duplicate_evidence_ids():
    daily = _daily()
    daily["bars"][0]["open_time_ms"] -= 86_400_000
    daily["bars"][0]["close_time_ms"] -= 86_400_000
    daily["bars"][0]["available_at_ms"] -= 86_400_000
    gap = evaluate_previous_day_candle_learning(
        _training(), daily, observed_at_ms=NOW
    )
    assert gap["status"] == "invalid_data"
    assert gap["reason"] == "daily_ohlc_time_or_identity_invalid_or_gap"

    duplicate = _daily()
    duplicate["bars"][1]["evidence_id"] = duplicate["bars"][0]["evidence_id"]
    dup = evaluate_previous_day_candle_learning(
        _training(), duplicate, observed_at_ms=NOW
    )
    assert dup["status"] == "invalid_data"


def test_lesson26_requires_daily_interval_and_explicit_freshness():
    daily = _daily()
    daily["interval_ms"] = 3_600_000
    out = evaluate_previous_day_candle_learning(
        _training(), daily, observed_at_ms=NOW
    )
    assert out["status"] == "partial"

    stale = _daily()
    stale["max_bar_age_ms"] = 1_000
    out = evaluate_previous_day_candle_learning(
        _training(), stale, observed_at_ms=NOW
    )
    assert out["status"] == "partial"
    assert out["reason"] == "daily_feed_coverage_or_freshness_insufficient"



def test_lesson26_matches_latest_trained_engulfing_rule_without_directional_vote():
    training = _training()
    daily = _daily()
    # Turn the latest closed candle into a bearish engulfing candle.
    daily["bars"][1].update({"open": 104, "high": 105, "low": 98, "close": 99})
    out = evaluate_previous_day_candle_learning(training, daily, observed_at_ms=NOW)
    assert out["status"] == "available"
    assert out["instrument_id"] == "BTCUSDT"
    assert out["pattern_match_count"] == 1
    assert out["pattern_matches"][0]["rule_id"] == "bearish_engulfing"
    assert out["pattern_matches"][0]["observed_pattern_direction"] == "bearish"
    assert out["pattern_matches"][0]["learned_expected_direction"] == "bearish"
    assert out["stance"] == "unknown"
    assert out["pattern_matches"][0]["abstain_reason"] == "uncalibrated_directional_rule_abstained"
    assert out["abstained"] is True
    assert out["directional_vote_created"] is False
    assert out["score"] is None


def _synthetic_training_bars(count=72):
    day = 86_400_000
    first_open = (NOW // day) * day - (count + 10) * day
    rows = []
    for index in range(count):
        opened = first_open + index * day
        if index % 3 == 0:
            op, hi, lo, cl = 102.0, 103.0, 98.0, 99.0
        elif index % 3 == 1:
            op, hi, lo, cl = 98.0, 104.0, 97.0, 103.0
        else:
            op, hi, lo, cl = 103.0, 105.0, 102.0, 104.0
        rows.append({
            "evidence_id": f"synthetic:{index}",
            "open_time_ms": opened, "close_time_ms": opened + day,
            "available_at_ms": opened + day,
            "open": op, "high": hi, "low": lo, "close": cl,
        })
    return rows


def test_lesson26_fits_rule_statistics_from_prior_closed_daily_outcomes():
    bars = _synthetic_training_bars()
    cutoff = bars[-1]["close_time_ms"]
    trained = train_previous_day_candle_rules(
        bars, instrument_id="BTCUSDT", source_id="synthetic-archive",
        as_of_ms=cutoff, available_at_ms=cutoff,
        min_samples=5, all_in_cost_bps=1.0, min_edge_bps=2.0,
    )
    assert trained["status"] == "available"
    bullish = next(rule for rule in trained["trained_rules"]
                   if rule["rule_id"] == "bullish_engulfing")
    assert bullish["training_sample_count"] >= 5
    assert bullish["expected_direction"] == "bullish"
    assert bullish["mean_net_return_bps"] > 2.0
    assert trained["training_bar_count"] == len(bars)
    assert trained["min_samples"] == 5
    assert trained["training_cutoff_ms"] == cutoff
    assert trained["directional_vote_created"] is False


def test_lesson26_rejects_modified_rule_manifest_fingerprint():
    training = _training()
    training["trained_rules"][1]["mean_net_return_bps"] += 1.0
    out = evaluate_previous_day_candle_learning(training, _daily(), observed_at_ms=NOW)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "training_manifest_fingerprint_mismatch"


def test_lesson26_training_rejects_lookahead_gap_and_weak_sample_population():
    bars = _synthetic_training_bars()
    cutoff = bars[-1]["close_time_ms"]
    future = [dict(row) for row in bars]
    future[-1]["available_at_ms"] = cutoff + 1
    rejected = train_previous_day_candle_rules(
        future, instrument_id="BTCUSDT", source_id="archive",
        as_of_ms=cutoff, available_at_ms=cutoff, min_samples=5,
    )
    assert rejected["status"] == "invalid_data"

    gap = [dict(row) for row in bars]
    gap[10]["open_time_ms"] += 86_400_000
    rejected = train_previous_day_candle_rules(
        gap, instrument_id="BTCUSDT", source_id="archive",
        as_of_ms=cutoff, available_at_ms=cutoff, min_samples=5,
    )
    assert rejected["status"] == "invalid_data"

    weak = train_previous_day_candle_rules(
        bars[:5], instrument_id="BTCUSDT", source_id="archive",
        as_of_ms=bars[4]["close_time_ms"],
        available_at_ms=bars[4]["close_time_ms"], min_samples=20,
    )
    assert weak["status"] == "insufficient_data"
    assert weak["score"] is None


def test_lesson26_rejects_training_evidence_overlap_with_market_candles():
    training = _training()
    daily = _daily()
    training["training_evidence_ids"][0] = daily["bars"][0]["evidence_id"]
    training["training_fingerprint_sha256"] = _lesson26_training_fingerprint(
        instrument_id=training["instrument_id"], source_id=training["source_id"],
        training_cutoff_ms=training["training_cutoff_ms"],
        training_evidence_ids=training["training_evidence_ids"],
        trained_rules=training["trained_rules"],
        all_in_cost_bps=training["all_in_cost_bps"],
        min_edge_bps=training["min_edge_bps"], min_samples=training["min_samples"],
    )
    out = evaluate_previous_day_candle_learning(training, daily, observed_at_ms=NOW)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "training_and_market_evidence_overlap"

def test_lesson26_rejects_training_asset_mismatch_and_future_training_cutoff():
    training = _training()
    daily = _daily()
    training["instrument_id"] = "ETHUSDT"
    mismatch = evaluate_previous_day_candle_learning(training, daily, observed_at_ms=NOW)
    assert mismatch["status"] == "invalid_data"
    assert mismatch["reason"] == "training_daily_instrument_mismatch"

    training = _training()
    training["training_cutoff_ms"] = daily["as_of_ms"] + 1
    training["training_last_close_time_ms"] = daily["as_of_ms"] + 1
    training["training_last_open_time_ms"] = daily["as_of_ms"] + 1 - 86_400_000 + 1
    training["training_first_open_time_ms"] = training["training_last_open_time_ms"] - 9 * 86_400_000
    future = evaluate_previous_day_candle_learning(training, daily, observed_at_ms=NOW)
    assert future["status"] == "invalid_data"
    assert future["reason"] == "training_or_daily_feed_available_after_as_of_cutoff"


def test_lesson26_abstains_on_unsupported_or_malformed_pattern_rule():
    training = _training()
    training["trained_rules"] = [{"rule_id": "unknown-pattern"}]
    unsupported = evaluate_previous_day_candle_learning(training, _daily(), observed_at_ms=NOW)
    assert unsupported["status"] == "invalid_data"
    assert unsupported["score"] is None

    training = _training()
    training["trained_rules"] = [{"rule_id": "doji", "max_body_to_range": 2.0}]
    malformed = evaluate_previous_day_candle_learning(training, _daily(), observed_at_ms=NOW)
    assert malformed["status"] == "invalid_data"
    assert malformed["score"] is None


def _lesson27_rows(values, *, interval_ms=1_000, source="returns-feed",
                    instrument="BTC-USDT", initial_price=100.0):
    first_close_time = NOW-(len(values)-1)*interval_ms
    previous_close = initial_price
    rows = []
    for index, value in enumerate(values):
        close_time = first_close_time+index*interval_ms
        close = previous_close*(1.0+value/100.0)
        rows.append({
            "source_id": source, "instrument_id": instrument,
            "evidence_id": f"return-evidence:{instrument}:{close_time}",
            "previous_close_time_ms": close_time-interval_ms,
            "close_time_ms": close_time, "available_at_ms": close_time,
            "previous_close_price": previous_close, "close_price": close,
        })
        previous_close = close
    return rows


def _lesson27_policy(*, as_of_ms=NOW, min_samples=20, interval_ms=1_000,
                     source="returns-feed", instrument="BTC-USDT",
                     max_abs_return_pct=20.0):
    return {
        "source_id": source, "instrument_id": instrument,
        "interval_ms": interval_ms, "min_samples": min_samples,
        "max_age_ms": 10_000*interval_ms, "as_of_ms": as_of_ms,
        "high_persistence_threshold": 0.25,
        "max_abs_return_pct": max_abs_return_pct,
    }


def test_lesson27_measures_absolute_return_persistence_without_directional_vote():
    values = [1, -1, 2, -2, 3, -3, 4, -4, 5, -5,
              6, -6, 7, -7, 8, -8, 9, -9, 10, -10]
    out = analyze_volatility_clustering(
        _lesson27_rows(values), observed_at_ms=NOW,
        policy=_lesson27_policy(min_samples=20),
    )
    assert out["status"] == "available"
    assert out["sample_count"] == 20 and out["paired_sample_count"] == 19
    assert out["volatility_persistence_state"] == "high_volatility_clustering"
    assert out["stance"] == "unknown"
    assert out["risk_context_only"] is True
    assert out["directional_vote_created"] is False
    assert out["forecast_generated"] is False
    assert out["score"] is None


def test_lesson27_rejects_return_that_cannot_be_reconciled_to_close_prices():
    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    rows[0]["return_pct"] = 99.0
    out = analyze_volatility_clustering(rows, observed_at_ms=NOW,
                                        policy=_lesson27_policy(min_samples=20))
    assert out["status"] == "invalid_data"
    assert out["reason"] == "supplied_return_does_not_match_close_prices"

    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    rows[0]["close_price"] = 0.0
    out = analyze_volatility_clustering(rows, observed_at_ms=NOW,
                                        policy=_lesson27_policy(min_samples=20))
    assert out["status"] == "invalid_data"


def test_lesson27_requires_asset_source_evidence_and_time_binding():
    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    rows[3]["instrument_id"] = "ETH-USDT"
    out = analyze_volatility_clustering(rows, observed_at_ms=NOW,
                                        policy=_lesson27_policy(min_samples=20))
    assert out["status"] == "invalid_data"

    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    rows[4]["source_id"] = "other-feed"
    out = analyze_volatility_clustering(rows, observed_at_ms=NOW,
                                        policy=_lesson27_policy(min_samples=20))
    assert out["status"] == "invalid_data"

    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    rows[4]["evidence_id"] = rows[3]["evidence_id"]
    out = analyze_volatility_clustering(rows, observed_at_ms=NOW,
                                        policy=_lesson27_policy(min_samples=20))
    assert out["status"] == "invalid_data"


def test_lesson27_rejects_broken_price_chain_even_when_timestamps_are_continuous():
    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    rows[8]["previous_close_price"] *= 1.01
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW,
        policy=_lesson27_policy(min_samples=20),
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "return_price_chain_mismatch"


def test_lesson27_rejects_gaps_future_availability_and_stale_cutoffs():
    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    rows[8]["close_time_ms"] += 1_000
    out = analyze_volatility_clustering(rows, observed_at_ms=NOW,
                                         policy=_lesson27_policy(min_samples=20))
    assert out["status"] == "invalid_data"

    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    rows[-1]["available_at_ms"] = NOW+1
    out = analyze_volatility_clustering(rows, observed_at_ms=NOW,
                                         policy=_lesson27_policy(min_samples=20))
    assert out["status"] == "invalid_data"

    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    policy = _lesson27_policy(as_of_ms=NOW+20_000, min_samples=20)
    policy["max_age_ms"] = 1_000
    out = analyze_volatility_clustering(rows, observed_at_ms=NOW+20_000, policy=policy)
    assert out["status"] == "insufficient_data"


def test_lesson27_requires_at_least_twenty_samples_and_explicit_asof():
    rows = _lesson27_rows([1, -1, 2, -2, 3, -3]*4)
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW, policy=_lesson27_policy(min_samples=19))
    assert out["status"] == "invalid_request"

    policy = _lesson27_policy(min_samples=20)
    policy.pop("as_of_ms")
    out = analyze_volatility_clustering(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_request"


def test_lesson27_abstains_when_absolute_return_variance_is_zero():
    rows = _lesson27_rows([1, -1, 1, -1, 1, -1]*4)
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW, policy=_lesson27_policy(min_samples=20))
    assert out["status"] == "partial"
    assert out["stance"] == "unknown"
    assert out["reason"] == "volatility_persistence_not_measurable"


def test_lesson27_scaled_correlation_remains_finite_for_extreme_returns():
    values = [1e300, -1, 2, -2, 3, -3, 4, -4, 5, -5,
              6, -6, 7, -7, 8, -8, 9, -9, 10, -10]
    rows = _lesson27_rows(values, initial_price=1e-300)
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW,
        policy=_lesson27_policy(min_samples=20, max_abs_return_pct=1e301))
    assert out["status"] == "available"
    assert math.isfinite(out["lag1_abs_return_correlation"])
    assert -1.0 <= out["lag1_abs_return_correlation"] <= 1.0


def test_lesson27_reaches_lesson30_as_non_voting_risk_context():
    from backend.learning.storm_genesis_market_dynamics import run_lessons_26_to_30
    out = run_lessons_26_to_30({
        "previous_day_training": _training(),
        "daily_candles": _daily(),
        "returns": _lesson27_rows([1, -1, 2, -2, 3, -3]*4),
        "volatility_policy": _lesson27_policy(min_samples=20),
        "lesson_results_1_to_25": {},
    }, observed_at_ms=NOW)
    lesson27 = out["lessons"]["27"]
    assert lesson27["status"] == "available"
    assert lesson27["stance"] == "unknown"
    assert lesson27["instrument_id"] == "BTC-USDT"
    assert lesson27["directional_vote_created"] is False
    assert out["lessons"]["30"]["lesson_statuses"]["27"] == "available"
    assert 27 in out["lessons"]["30"]["eligible_lessons"]
    assert out["genesis_score"] is None and out["verdict"] == "UNKNOWN"


def test_lesson28_requires_survivorship_control_and_common_snapshot():
    rows=[{"instrument_id":x,"source_id":"feed","snapshot_time_ms":NOW-100,
           "available_at_ms":NOW-50,"return_pct":r,
           "return_window_ms":86_400_000,"quote_currency":"USDT","market_type":"spot","universe_snapshot_id":"universe-v1"}
          for x,r in [("A",5),("B",1),("C",2)]]
    policy={"min_assets":3,"max_age_ms":1_000,"relative_strength_threshold_pct":1,
            "max_abs_return_pct":100,"snapshot_time_ms":NOW-100,
            "candidate_instrument_id":"A","source_id":"feed",
            "return_window_ms":86_400_000,"quote_currency":"USDT","market_type":"spot","universe_snapshot_id":"universe-v1",
            "candidate_side":"long","survivorship_controlled":True}
    out=analyze_cross_sectional_strength(rows,observed_at_ms=NOW,policy=policy)
    assert out["status"]=="available" and out["stance"]=="supports"
    policy["survivorship_controlled"]=False
    assert analyze_cross_sectional_strength(rows,observed_at_ms=NOW,policy=policy)["status"]=="partial"


def test_lesson28_maps_relative_strength_to_short_and_unknown_candidates():
    rows=[{"instrument_id":x,"source_id":"feed","snapshot_time_ms":NOW-100,
           "available_at_ms":NOW-50,"return_pct":r,
           "return_window_ms":86_400_000,"quote_currency":"USDT","market_type":"spot","universe_snapshot_id":"universe-v1"}
          for x,r in [("A",-5),("B",-1),("C",-2)]]
    policy={"min_assets":3,"max_age_ms":1_000,"relative_strength_threshold_pct":1,
            "max_abs_return_pct":100,"snapshot_time_ms":NOW-100,
            "candidate_instrument_id":"A","source_id":"feed",
            "return_window_ms":86_400_000,"quote_currency":"USDT","market_type":"spot","universe_snapshot_id":"universe-v1",
            "candidate_side":"short","survivorship_controlled":True}
    short = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert short["status"] == "available"
    assert short["market_relative_state"] == "underperforming"
    assert short["stance"] == "supports"

    policy.pop("candidate_side")
    unknown = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert unknown["status"] == "available"
    assert unknown["stance"] == "unknown"


def test_lesson28_rejects_mixed_return_windows_sources_and_duplicate_case_aliases():
    rows=[{"instrument_id":x,"source_id":"feed","snapshot_time_ms":NOW-100,
           "available_at_ms":NOW-50,"return_pct":r,
           "return_window_ms":86_400_000,"quote_currency":"USDT","market_type":"spot","universe_snapshot_id":"universe-v1"}
          for x,r in [("A",5),("B",1),("C",2)]]
    policy={"min_assets":3,"max_age_ms":1_000,"relative_strength_threshold_pct":1,
            "max_abs_return_pct":100,"snapshot_time_ms":NOW-100,
            "candidate_instrument_id":"A","source_id":"feed",
            "return_window_ms":86_400_000,"quote_currency":"USDT","market_type":"spot","universe_snapshot_id":"universe-v1",
            "candidate_side":"long","survivorship_controlled":True}

    mixed = [dict(row) for row in rows]
    mixed[1]["return_window_ms"] = 3_600_000
    assert analyze_cross_sectional_strength(
        mixed, observed_at_ms=NOW, policy=policy
    )["status"] == "partial"

    aliases = [dict(row) for row in rows]
    aliases[1]["instrument_id"] = "a"
    assert analyze_cross_sectional_strength(
        aliases, observed_at_ms=NOW, policy=policy
    )["reason"] == "duplicate_peer_instrument_identity"

    other_source = [dict(row) for row in rows]
    other_source[1]["source_id"] = "other-feed"
    assert analyze_cross_sectional_strength(
        other_source, observed_at_ms=NOW, policy=policy
    )["status"] == "partial"


def test_lesson28_requires_same_historical_universe_snapshot():
    rows=[{"instrument_id":x,"source_id":"feed","snapshot_time_ms":NOW-100,
           "available_at_ms":NOW-50,"return_pct":r,
           "return_window_ms":86_400_000,"quote_currency":"USDT","market_type":"spot",
           "universe_snapshot_id":"universe-v1"}
          for x,r in [("A",5),("B",1),("C",2)]]
    policy={"min_assets":3,"max_age_ms":1_000,"relative_strength_threshold_pct":1,
            "max_abs_return_pct":100,"snapshot_time_ms":NOW-100,
            "candidate_instrument_id":"A","source_id":"feed",
            "return_window_ms":86_400_000,"quote_currency":"USDT","market_type":"spot",
            "universe_snapshot_id":"universe-v1","candidate_side":"long",
            "survivorship_controlled":True}
    rows[2]["universe_snapshot_id"] = "different-universe"
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"


def test_lesson29_detects_concentration_and_rejects_overallocation():
    policy={"source_id":"portfolio-snapshot","available_at_ms":NOW-10,
            "snapshot_time_ms":NOW-20,"max_age_ms":1_000,
            "max_single_bucket_weight":0.6,"max_concentration_hhi":0.5}
    rows=[{"exposure_id":"e1","risk_bucket":"tech","weight":0.8},
          {"exposure_id":"e2","risk_bucket":"other","weight":0.2}]
    out=analyze_candidate_exposure_risk(rows,observed_at_ms=NOW,policy=policy)
    assert out["status"]=="available" and out["stance"]=="contradicts"
    rows[0]["weight"]=1.1
    assert analyze_candidate_exposure_risk(rows,observed_at_ms=NOW,policy=policy)["status"]=="invalid_data"


def test_lesson29_rejects_stale_exposure_snapshot():
    policy={"source_id":"portfolio-snapshot","available_at_ms":NOW-1_000,
            "snapshot_time_ms":NOW-2_000,"max_age_ms":1_000,
            "max_single_bucket_weight":0.6,"max_concentration_hhi":0.5}
    out=analyze_candidate_exposure_risk(
        [{"exposure_id":"e1","risk_bucket":"tech","weight":1.0}],
        observed_at_ms=NOW,policy=policy)
    assert out["status"] == "insufficient_data"
    assert out["reason"] == "portfolio_exposure_snapshot_stale"


def test_lesson29_normalizes_bucket_and_exposure_identity_case():
    policy={"source_id":"portfolio-snapshot","available_at_ms":NOW-10,
            "snapshot_time_ms":NOW-20,"max_age_ms":1_000,
            "max_single_bucket_weight":0.6,"max_concentration_hhi":0.5}
    rows=[{"exposure_id":"e1","risk_bucket":"tech","weight":0.4},
          {"exposure_id":"e2","risk_bucket":"TECH","weight":0.4},
          {"exposure_id":"e3","risk_bucket":"other","weight":0.2}]
    out=analyze_candidate_exposure_risk(rows,observed_at_ms=NOW,policy=policy)
    assert out["risk_bucket_weights"]["tech"] == 0.8
    assert out["stance"] == "contradicts"

    rows[1]["exposure_id"] = "E1"
    dup=analyze_candidate_exposure_risk(rows,observed_at_ms=NOW,policy=policy)
    assert dup["status"] == "invalid_data"


def _lesson30_results():
    results = {}
    for lesson_id in range(1, 30):
        item = {
            "status": "available",
            "evidence_ids": [f"e{lesson_id}"],
            "event_ids": [f"v{lesson_id}"],
        }
        if lesson_id not in (20, 25):
            item.update({
                "source_id": f"source-{lesson_id}",
                "observed_at_ms": NOW - 100,
                "available_at_ms": NOW - 100,
            })
        if lesson_id == 25:
            item["status"] = "evidence_assembled_not_decision_ready"
        results[str(lesson_id)] = item
    return results


def test_lesson30_is_non_voting_and_fails_closed_on_missing_lessons():
    results=_lesson30_results()
    out=coordinate_lessons_1_to_29(results,observed_at_ms=NOW,
        previous_day_candle_training=_training(),previous_day_candle_observations=_daily())
    assert out["status"]=="available" and out["independent_vote"] is False
    del results["13"]
    out=coordinate_lessons_1_to_29(results,observed_at_ms=NOW,
        previous_day_candle_training=_training(),previous_day_candle_observations=_daily())
    assert out["status"] == "partial"
    assert out["integration_gate"] == "pass"
    assert 13 in out["excluded_lessons"]
    assert 13 not in out["eligible_lessons"]
    assert out["verdict"]=="UNKNOWN"


def test_lesson30_detects_duplicate_evidence_and_never_scores():
    results=_lesson30_results()
    results["4"]["evidence_ids"]=["shared"]
    results["8"]["evidence_ids"]=["shared"]
    out=coordinate_lessons_1_to_29(results,observed_at_ms=NOW,
        previous_day_candle_training=_training(),previous_day_candle_observations=_daily())
    assert out["cross_lesson_overlap"]["deduplication_required"] is True
    assert out["status"] == "partial"
    assert out["integration_gate"] == "pass"
    assert set(out["overlap_affected_lessons"]) == {4, 8}
    assert 4 not in out["eligible_lessons"] and 8 not in out["eligible_lessons"]
    assert out["genesis_score"] is None and out["verdict"]=="UNKNOWN"


def test_lesson30_requires_source_and_time_for_available_voting_lessons():
    results = _lesson30_results()
    results["1"].pop("source_id")
    results["1"].pop("observed_at_ms")
    results["1"].pop("available_at_ms")
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert out["status"] == "partial"
    assert 1 in out["provenance_invalid_lessons"]
    assert "LESSON_PROVENANCE_OR_TIME_INVALID" in out["reason_codes"]


def test_lesson30_rejects_partial_lesson20_checkpoint_and_duplicate_local_ids():
    results = _lesson30_results()
    results["20"]["status"] = "partial"
    results["4"]["evidence_ids"] = ["same", "same"]
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert out["status"] == "partial"
    assert 20 in out["unavailable_lessons"]
    assert 4 in out["excluded_lessons"]
    assert out["integration_gate"] == "pass"
    assert out["duplicate_ids_within_lesson"]


def test_lesson30_abstaining_lesson_does_not_poison_valid_overlap_owner():
    results = _lesson30_results()
    results["3"]["status"] = "partial"
    results["3"]["evidence_ids"] = ["shared"]
    results["4"]["evidence_ids"] = ["shared"]
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert out["status"] == "partial"
    assert out["cross_lesson_overlap"]["evidence_overlaps"] == []
    assert 3 in out["excluded_lessons"]
    assert 4 in out["eligible_lessons"]
    assert out["integration_gate"] == "pass"


def test_lesson30_blocks_only_when_no_valid_voting_lesson_remains():
    results = _lesson30_results()
    for lesson_id in range(1, 30):
        if lesson_id not in (20, 25):
            results[str(lesson_id)]["status"] = "partial"
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert out["status"] == "partial"
    assert out["integration_gate"] == "blocked"
    assert out["eligible_lessons"] == []


def test_runner_exposes_lessons_26_to_30_and_shadow_only():
    out=run_lessons_26_to_30({"previous_day_training":_training(),"daily_candles":_daily(),
        "lesson_results_1_to_25":{str(i):{"status":"available"} for i in range(1,26)}},
        observed_at_ms=NOW)
    assert set(out["lessons"])=={"26","27","28","29","30"}
    assert out["mode"]=="SHADOW_ONLY" and out["genesis_score"] is None


def test_lesson27_is_preserved_through_full_genesis_and_non_voting_coordinators():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence
    rows = _lesson27_rows([1, -1, 2, -2, 3, -3, 4, -4, 5, -5,
                           6, -6, 7, -7, 8, -8, 9, -9, 10, -10])
    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "market_dynamics_payload": {
            "returns": rows,
            "volatility_policy": _lesson27_policy(min_samples=20),
        },
    })
    lesson27 = out["lesson_26_to_29"]["lessons"]["27"]
    assert lesson27["status"] == "available"
    assert lesson27["stance"] == "unknown"
    assert lesson27["directional_vote_created"] is False
    assert out["lesson_25_final_coordination"]["lesson_statuses"]["27"]["status"] == "available"
    assert out["lesson_30_final_integration_audit"]["lesson_statuses"]["27"] == "available"
    assert 27 in out["lesson_30_final_integration_audit"]["eligible_lessons"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False
