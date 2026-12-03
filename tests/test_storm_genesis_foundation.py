import csv
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
import zipfile

import pytest

from backend.learning.storm_genesis_foundation import (
    analyze_candles, analyze_return_risk, analyze_volume_quality, detect_swings,
    normalize_ohlcv, resample_ohlcv, run_foundation,
)

NOW = 1_800_000_000_000
MINUTE = 60_000


def make_bars(count=30, start=NOW - 30 * MINUTE):
    rows = []
    price = 100.0
    for i in range(count):
        op = price
        cl = op + (0.4 if i % 3 else -0.2)
        hi = max(op, cl) + 0.3
        lo = min(op, cl) - 0.25
        rows.append({"open_time_ms": start + i * MINUTE, "close_time_ms": start + (i + 1) * MINUTE,
                     "open": op, "high": hi, "low": lo, "close": cl,
                     "volume": 10 + i, "quote_volume": (10 + i) * cl,
                     "trade_count": 5 + i, "taker_buy_base_volume": (10 + i) * 0.55})
        price = cl
    return rows


def normalized(rows=None, **kwargs):
    return normalize_ohlcv(rows or make_bars(), observed_at_ms=NOW,
                           expected_interval_ms=MINUTE, **kwargs)


def test_normalizer_sorts_and_excludes_unclosed_and_future_bars():
    rows = make_bars(3)
    rows.reverse()
    rows.append({**make_bars(1)[0], "open_time_ms": NOW, "close_time_ms": NOW + MINUTE})
    out = normalized(rows)
    assert [b["open_time_ms"] for b in out["bars"]] == sorted(b["open_time_ms"] for b in out["bars"])
    assert out["quality"]["rejected"]["unclosed"] == 1
    assert out["status"] == "partial"


def test_normalizer_rejects_conflicting_duplicate_timestamp():
    a = make_bars(1)[0]
    b = {**a, "close": a["close"] + 0.1, "high": a["high"] + 0.2}
    out = normalized([a, b])
    assert out["bars"] == []
    assert out["quality"]["rejected"]["conflicting_duplicate"] == 1


def test_normalizer_keeps_exact_duplicate_only_once():
    a = make_bars(1)[0]
    out = normalized([a, a])
    assert len(out["bars"]) == 1
    assert out["quality"]["rejected"]["exact_duplicate"] == 1


def test_invalid_ohlc_rejected():
    a = make_bars(1)[0]
    a["high"] = a["low"] - 1
    out = normalized([a])
    assert not out["bars"]
    assert out["quality"]["rejected"]["invalid_ohlc"] == 1


def test_gap_is_reported_and_not_filled():
    rows = make_bars(4)
    rows.pop(2)
    out = normalized(rows)
    assert len(out["bars"]) == 3
    assert out["quality"]["gap_count"] == 1
    assert out["status"] == "partial"


def test_candle_geometry_fields_are_bounded():
    out = analyze_candles(normalized())
    c = out["candles"][0]
    assert 0 <= c["close_location"] <= 1
    assert c["range_pct_of_open"] >= 0
    assert c["body_to_range"] <= 1


def test_resample_requires_complete_aligned_groups():
    rows = make_bars(6, start=NOW - 6 * MINUTE)
    norm = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    out = resample_ohlcv(norm, base_interval_ms=MINUTE, target_interval_ms=3 * MINUTE)
    assert len(out["bars"]) == 2
    assert out["bars"][0]["volume"] == sum(x["volume"] for x in rows[:3])
    assert out["quality"]["no_synthetic_fill"] is True


def test_resample_drops_incomplete_group():
    rows = make_bars(5, start=NOW - 5 * MINUTE)
    norm = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    out = resample_ohlcv(norm, base_interval_ms=MINUTE, target_interval_ms=3 * MINUTE)
    assert len(out["bars"]) == 1
    assert out["quality"]["incomplete_buckets_dropped"] == 1


def test_resample_rejects_non_multiple_interval():
    out = resample_ohlcv(normalized(), base_interval_ms=MINUTE, target_interval_ms=90_000)
    assert out["status"] == "invalid_request"


def test_return_risk_metrics_and_drawdown():
    out = analyze_return_risk([100, 110, 99, 108.9], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW-3*MINUTE, NOW-2*MINUTE, NOW-MINUTE, NOW], min_returns=2)
    assert out["status"] == "available"
    assert out["max_drawdown"] == pytest.approx(0.1)
    assert out["cumulative_return"] == pytest.approx(0.089)
    assert out["historical_var_loss"] is not None
    assert out["historical_cvar_loss"] is not None


def test_return_risk_requires_positive_finite_closes():
    assert analyze_return_risk([100, 0, 105], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW-2*MINUTE, NOW-MINUTE, NOW])["status"] == "invalid_data"
    assert analyze_return_risk([100, float("nan")], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW-MINUTE, NOW])["status"] == "invalid_data"


def test_return_risk_marks_small_sample_insufficient_not_failed():
    out = analyze_return_risk([100, 101, 102], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW-2*MINUTE, NOW-MINUTE, NOW], min_returns=20)
    assert out["status"] == "insufficient_data"
    assert out["score"] is None


def test_volume_quality_uses_prior_only_baseline():
    rows = make_bars(5)
    rows[-1]["volume"] = 1000
    out = analyze_volume_quality(rows, baseline_window=3)
    assert out["relative_volume"] > 1
    assert out["score"] is None


def test_volume_quality_does_not_invent_quote_volume_or_depth():
    rows = [{"close": 100, "volume": 10}, {"close": 102, "volume": 12}]
    out = analyze_volume_quality(rows)
    assert out["relative_quote_volume"] is None
    assert out["spread_bps"] is None
    assert out["depth_imbalance"] is None


def test_volume_quality_detects_descriptive_price_volume_divergence():
    rows = [{"close": 100, "volume": 20}, {"close": 102, "volume": 10}]
    out = analyze_volume_quality(rows, baseline_window=2)
    assert out["price_volume_divergence"] == "price_up_volume_down"


def test_swing_detection_only_emits_confirmed_pivots():
    bars = [
        {"open_time_ms": i * MINUTE + 1, "close_time_ms": (i + 1) * MINUTE + 1,
         "open": (h + l) / 2, "high": h, "low": l, "close": (h + l) / 2, "volume": 1}
        for i, (h, l) in enumerate([(2, 1), (3, 2), (5, 3), (4, 2), (3, 1), (4, 2)])
    ]
    out = detect_swings(bars, left_bars=1, right_bars=1, expected_interval_ms=MINUTE, observed_at_ms=NOW)
    high = next(x for x in out["swings"] if x["type"] == "swing_high")
    assert high["index"] == 2
    assert high["confirmed_at_ms"] == bars[3]["close_time_ms"]
    assert out["lookahead_safe"] is True


def test_swing_detection_returns_insufficient_for_too_few_bars():
    out = detect_swings([{"open_time_ms": i * MINUTE + 1, "close_time_ms": (i + 1) * MINUTE + 1,
                          "open": 2, "high": 3, "low": 1, "close": 2, "volume": 1}
                         for i in range(3)],
                        left_bars=2, right_bars=2, expected_interval_ms=MINUTE, observed_at_ms=NOW)
    assert out["status"] == "insufficient_data"
    assert out["structure"] == "insufficient_structure"


def test_pipeline_is_shadow_only_and_never_scores():
    payload = {"bars": make_bars(30), "observed_at_ms": NOW, "interval_ms": MINUTE,
               "minimum_returns": 10, "target_interval_ms": 5 * MINUTE}
    out = run_foundation(payload)
    assert out["status"] == "available"
    assert out["read_only"] and out["shadow_only"]
    assert not out["real_orders_enabled"]
    assert not out["candidate_membership_changed"]
    assert out["score_1_to_10"] is None
    assert out["lesson_1_market_structure"] is None
    assert out["lesson_2_candles"]["candle_count"] == 30
    assert out["lesson_3_returns_risk"]["status"] == "available"
    assert out["resampled"]["status"] == "available"
    assert out["lesson_3_returns_risk"]["timestamp_order_verified"] is True
    assert out["lesson_5_trend_structure"]["interval_integrity"] is True


def test_foundation_execution_gate_blocks_partial_lesson_3_risk_metrics(monkeypatch):
    import backend.learning.storm_genesis_foundation as foundation

    monkeypatch.setattr(foundation, "analyze_candles", lambda _bars: {"status": "available"})
    monkeypatch.setattr(
        foundation, "analyze_volume_quality",
        lambda *_args, **_kwargs: {"status": "available"},
    )
    monkeypatch.setattr(
        foundation, "detect_swings",
        lambda *_args, **_kwargs: {"status": "available"},
    )

    closes = [1e-200, 1.0, 1e200]
    bars = []
    for i, close in enumerate(closes):
        bars.append({
            "open_time_ms": NOW - (3 - i) * MINUTE,
            "close_time_ms": NOW - (2 - i) * MINUTE,
            "open": close, "high": close, "low": close, "close": close,
            "volume": 1.0,
        })
    out = run_foundation({
        "bars": bars, "observed_at_ms": NOW, "interval_ms": MINUTE,
        "minimum_returns": 2,
    })
    assert out["lesson_3_returns_risk"]["status"] == "partial"
    assert out["lesson_statuses"]["lesson_2"] == "available"
    assert out["lesson_statuses"]["lesson_4"] == "available"
    assert out["lesson_statuses"]["lesson_5"] == "available"
    assert out["execution_status"] == "partial"
    assert out["score_1_to_10"] is None
    assert out["real_orders_enabled"] is False

def test_cli_accepts_json_and_outputs_json():
    payload = {"bars": make_bars(4), "observed_at_ms": NOW, "interval_ms": MINUTE,
               "minimum_returns": 2}
    proc = subprocess.run([sys.executable, "-m", "backend.learning.storm_genesis_foundation"],
                          cwd=Path(__file__).parents[1], input=json.dumps(payload), text=True,
                          capture_output=True, check=False)
    assert proc.returncode == 0
    result = json.loads(proc.stdout)
    assert result["status"] == "available"
    assert result["real_orders_enabled"] is False


def test_normalizer_requires_known_close_time_for_point_in_time_safety():
    row = make_bars(1)[0]
    row.pop("close_time_ms")
    out = normalize_ohlcv([row], observed_at_ms=NOW, require_closed=True)
    assert out["bars"] == []
    assert out["quality"]["rejected"]["close_time_unknown"] == 1


def test_swing_detection_refuses_unknown_confirmation_close_time():
    bars = [
        {"open_time_ms": i * MINUTE + 1, "open": (h + l) / 2,
         "high": h, "low": l, "close": (h + l) / 2, "volume": 1}
        for i, (h, l) in enumerate([(2, 1), (3, 2), (5, 3), (4, 2), (3, 1)])
    ]
    out = detect_swings(bars, left_bars=1, right_bars=1, expected_interval_ms=MINUTE, observed_at_ms=NOW)
    assert out["status"] == "invalid_data"
    assert out["lookahead_safe"] is False


def test_pipeline_preserves_partial_data_quality_at_top_level():
    rows = make_bars(4)
    rows.pop(2)
    out = run_foundation({"bars": rows, "observed_at_ms": NOW, "interval_ms": MINUTE})
    assert out["status"] == "partial"
    assert out["normalization"]["quality"]["gap_count"] == 1
    assert out["lesson_4_volume_quality"]["status"] == "invalid_data"
    assert out["lesson_4_volume_quality"]["reason"] == "upstream_candle_gap"

def test_volume_quality_rejects_negative_liquidity_observations():
    rows = [
        {"close": 100, "volume": 10, "quote_volume": 1000},
        {"close": 101, "volume": 12, "quote_volume": 1212},
    ]
    out = analyze_volume_quality(
        rows, spread_bps=-2, bid_depth_quote=-100, ask_depth_quote=50,
        observed_at_ms=NOW, instrument_identity_key="binance|BTCUSDT|spot|BTC|USDT||",
        liquidity_evidence={"source":"binance_ws", "instrument_identity_key":"binance|BTCUSDT|spot|BTC|USDT||",
                            "timestamp_ms":NOW-1000, "received_at_ms":NOW-500}
    )
    assert out["spread_bps"] is None
    assert out["bid_depth_quote"] is None
    assert out["ask_depth_quote"] == 50
    assert out["depth_imbalance"] is None
    assert out["invalid_liquidity_fields"] == ["spread_bps", "bid_depth_quote"]


def test_swing_detection_rejects_non_monotonic_or_duplicate_open_times():
    bars = [
        {"open_time_ms": i * MINUTE + 1, "close_time_ms": (i + 1) * MINUTE + 1,
         "high": h, "low": l}
        for i, (h, l) in enumerate([(2, 1), (3, 2), (5, 3), (4, 2), (3, 1)])
    ]
    out_of_order = [bars[0], bars[2], bars[1], bars[3], bars[4]]
    duplicate_time = [bars[0], bars[1], {**bars[2], "open_time_ms": bars[1]["open_time_ms"]}, bars[3], bars[4]]
    assert detect_swings(out_of_order, left_bars=1, right_bars=1, expected_interval_ms=MINUTE, observed_at_ms=NOW)["status"] == "invalid_data"
    assert detect_swings(duplicate_time, left_bars=1, right_bars=1, expected_interval_ms=MINUTE, observed_at_ms=NOW)["status"] == "invalid_data"


def test_swing_detection_rejects_close_time_not_after_open_time():
    bars = [
        {"open_time_ms": i * MINUTE + 1, "close_time_ms": (i + 1) * MINUTE + 1,
         "high": h, "low": l}
        for i, (h, l) in enumerate([(2, 1), (3, 2), (5, 3), (4, 2), (3, 1)])
    ]
    bars[3]["close_time_ms"] = bars[3]["open_time_ms"]
    out = detect_swings(bars, left_bars=1, right_bars=1, expected_interval_ms=MINUTE, observed_at_ms=NOW)
    assert out["status"] == "invalid_data"
    assert out["lookahead_safe"] is False


def test_normalizer_rejects_zero_duration_candles():
    row = make_bars(1)[0]
    row["close_time_ms"] = row["open_time_ms"]
    out = normalized([row])
    assert out["bars"] == []
    assert out["quality"]["rejected"]["malformed"] == 1


def test_return_risk_rejects_non_integer_minimum_sample_size():
    out = analyze_return_risk([100, 101, 102], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW-2*MINUTE, NOW-MINUTE, NOW], min_returns=2.5)
    assert out["status"] == "invalid_request"
    assert out["score"] is None


def test_volume_quality_rejects_non_integer_baseline_window_without_crashing():
    rows = [{"close": 100, "volume": 10}, {"close": 101, "volume": 12}]
    out = analyze_volume_quality(rows, baseline_window=2.5)
    assert out["status"] == "invalid_request"


def test_volume_quality_does_not_use_negative_quote_volume():
    rows = [
        {"close": 100, "volume": 10, "quote_volume": 1000},
        {"close": 101, "volume": 12, "quote_volume": -1212},
    ]
    out = analyze_volume_quality(rows, baseline_window=2)
    assert out["latest_quote_volume"] is None
    assert out["relative_quote_volume"] is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("minimum_returns", 2.5),
        ("volume_baseline_window", 2.5),
        ("swing_left_bars", 1.5),
        ("swing_right_bars", True),
    ],
)
def test_foundation_pipeline_rejects_non_integer_learning_windows(field, value):
    payload = {"bars": make_bars(5), "observed_at_ms": NOW, "interval_ms": MINUTE,
               "minimum_returns": 2, field: value}
    out = run_foundation(payload)
    assert out["status"] == "invalid_request"
    assert out["real_orders_enabled"] is False


def test_swing_detection_requires_expected_interval():
    rows = make_bars(6)
    missing_interval = detect_swings(rows, left_bars=1, right_bars=1)
    assert missing_interval["status"] == "invalid_request"
    assert missing_interval["lookahead_safe"] is False
    checked = detect_swings(rows, left_bars=1, right_bars=1, expected_interval_ms=MINUTE, observed_at_ms=NOW)
    assert checked["status"] in ("available", "insufficient_data")
    assert checked["interval_integrity"] is True


def test_swing_detection_rejects_internal_interval_gap():
    rows = make_bars(6)
    rows[4]["open_time_ms"] += MINUTE
    rows[4]["close_time_ms"] += MINUTE
    out = detect_swings(rows, left_bars=1, right_bars=1, expected_interval_ms=MINUTE, observed_at_ms=NOW)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "unexpected_bar_interval"
    assert out["lookahead_safe"] is False


def test_normalizer_rejects_close_time_not_matching_expected_interval():
    row = make_bars(1)[0]
    row["close_time_ms"] -= 1
    out = normalized([row])
    assert out["bars"] == []
    assert out["quality"]["rejected"]["malformed"] == 1


def test_return_risk_requires_explicit_chronological_timestamps():
    assert analyze_return_risk([100, 101, 102], expected_interval_ms=MINUTE)["status"] == "invalid_request"
    assert analyze_return_risk([100, 101, 102], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW, NOW-MINUTE, NOW+MINUTE])["status"] == "invalid_data"
    assert analyze_return_risk([100, 101, 102], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW-MINUTE, NOW-MINUTE, NOW])["status"] == "invalid_data"


def test_return_risk_accepts_strictly_increasing_close_timestamps():
    out = analyze_return_risk([100, 101, 102],
                              expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW-2*MINUTE, NOW-MINUTE, NOW], min_returns=2)
    assert out["status"] == "available"
    assert out["timestamp_order_verified"] is True


def test_liquidity_values_require_fresh_instrument_matched_provenance():
    rows = [{"close": 100, "volume": 10}, {"close": 101, "volume": 12}]
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    evidence = {"source": "binance_ws", "instrument_identity_key": identity,
                "timestamp_ms": NOW-1000, "received_at_ms": NOW-500}
    out = analyze_volume_quality(rows, spread_bps=2, bid_depth_quote=1000,
                                 ask_depth_quote=800, observed_at_ms=NOW,
                                 instrument_identity_key=identity, liquidity_evidence=evidence)
    assert out["liquidity_provenance_status"] == "validated"
    assert out["spread_bps"] == 2
    assert out["bid_depth_quote"] == 1000


def test_liquidity_values_are_unavailable_without_provenance():
    rows = [{"close": 100, "volume": 10}, {"close": 101, "volume": 12}]
    out = analyze_volume_quality(rows, spread_bps=2, bid_depth_quote=1000,
                                 ask_depth_quote=800, observed_at_ms=NOW,
                                 instrument_identity_key="binance|BTCUSDT|spot|BTC|USDT||")
    assert out["liquidity_provenance_status"] == "missing"
    assert out["spread_bps"] is None and out["bid_depth_quote"] is None


def test_liquidity_values_reject_stale_future_or_mismatched_provenance():
    rows = [{"close": 100, "volume": 10}, {"close": 101, "volume": 12}]
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    base = {"source": "binance_ws", "instrument_identity_key": identity,
            "timestamp_ms": NOW-1000, "received_at_ms": NOW-500}
    stale = analyze_volume_quality(rows, spread_bps=2, observed_at_ms=NOW,
        instrument_identity_key=identity, liquidity_evidence={**base, "timestamp_ms": NOW-10000},
        max_liquidity_age_ms=5000)
    future = analyze_volume_quality(rows, spread_bps=2, observed_at_ms=NOW,
        instrument_identity_key=identity, liquidity_evidence={**base, "timestamp_ms": NOW+1})
    mismatch = analyze_volume_quality(rows, spread_bps=2, observed_at_ms=NOW,
        instrument_identity_key=identity, liquidity_evidence={**base, "instrument_identity_key": "other|ETHUSDT|spot|ETH|USDT||"})
    assert stale["spread_bps"] is None and stale["liquidity_provenance_status"] == "stale"
    assert future["spread_bps"] is None and future["liquidity_provenance_status"] == "future"
    assert mismatch["spread_bps"] is None and mismatch["liquidity_provenance_status"] == "instrument_mismatch"


def test_foundation_pipeline_preserves_timestamp_and_interval_integrity_contracts():
    rows = make_bars(12)
    out = run_foundation({"bars": rows, "observed_at_ms": NOW, "interval_ms": MINUTE,
                          "minimum_returns": 2, "swing_left_bars": 1, "swing_right_bars": 1})
    assert out["lesson_3_returns_risk"]["timestamp_order_verified"] is True
    assert out["lesson_5_trend_structure"]["interval_integrity"] is True
    assert out["lesson_5_trend_structure"]["expected_interval_ms"] == MINUTE


def test_foundation_pipeline_does_not_bridge_candle_gaps_for_swings():
    rows = make_bars(12)
    rows[6]["open_time_ms"] += MINUTE
    rows[6]["close_time_ms"] += MINUTE
    out = run_foundation({"bars": rows, "observed_at_ms": NOW, "interval_ms": MINUTE,
                          "minimum_returns": 2, "swing_left_bars": 1, "swing_right_bars": 1})
    assert out["normalization"]["quality"]["gap_count"] == 1
    assert out["lesson_3_returns_risk"]["status"] == "invalid_data"
    assert out["lesson_3_returns_risk"]["reason"] == "timestamps_must_match_expected_interval"
    assert out["lesson_5_trend_structure"]["status"] == "invalid_data"
    assert out["lesson_5_trend_structure"]["lookahead_safe"] is False


def test_foundation_pipeline_validates_liquidity_provenance_against_instrument():
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    out = run_foundation({
        "bars": make_bars(4), "observed_at_ms": NOW, "interval_ms": MINUTE,
        "minimum_returns": 2,
        "instrument": {"venue":"binance","symbol":"BTCUSDT","instrument_type":"spot",
                       "base_asset":"BTC","quote_asset":"USDT"},
        "spread_bps": 1.5, "bid_depth_quote": 1000, "ask_depth_quote": 900,
        "liquidity_evidence": {"source":"binance_ws","instrument_identity_key":identity,
                               "timestamp_ms":NOW-1000,"received_at_ms":NOW-500},
    })
    assert out["lesson_4_volume_quality"]["liquidity_provenance_status"] == "validated"
    assert out["lesson_4_volume_quality"]["spread_bps"] == 1.5



def test_foundation_pipeline_does_not_truncate_lesson_one_limits():
    payload = {
        "bars": make_bars(5), "observed_at_ms": NOW, "interval_ms": MINUTE,
        "instrument": {"venue": "binance", "symbol": "BTCUSDT", "instrument_type": "spot",
                       "base_asset": "BTC", "quote_asset": "USDT"},
        "orderbook": {"timestamp_ms": NOW - 1000, "bids": [[99, 1]], "asks": [[101, 1]]},
        "microstructure_observed_at_ms": NOW,
        "max_book_age_ms": 1000.5,
    }
    out = run_foundation(payload)
    assert out["lesson_1_market_structure"]["status"] == "invalid_request"
    assert out["lesson_1_market_structure"]["reason"] == "invalid_time_or_limits"



@pytest.mark.parametrize("confidence", ["not-a-number", True, 1.0, 0.5])
def test_pipeline_rejects_invalid_risk_confidence_without_crashing(confidence):
    out = run_foundation({
        "bars": make_bars(5), "observed_at_ms": NOW, "interval_ms": MINUTE,
        "minimum_returns": 2, "risk_confidence": confidence,
    })
    assert out["status"] == "invalid_request"
    assert out["score_1_to_10"] is None


def test_normalizer_rejects_boolean_numeric_ohlcv_fields_and_timestamps():
    row = make_bars(1)[0]
    row["open"] = True
    out = normalize_ohlcv([row], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert out["bars"] == []
    row = make_bars(1)[0]
    row["open_time_ms"] = True
    out = normalize_ohlcv([row], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert out["bars"] == []
    out = normalize_ohlcv(make_bars(1), observed_at_ms=True, expected_interval_ms=MINUTE)
    assert out["status"] == "invalid_request"
    out = normalize_ohlcv(make_bars(1), observed_at_ms=NOW, expected_interval_ms=True)
    assert out["status"] == "invalid_request"



def test_normalizer_does_not_replace_invalid_supplied_close_time_with_derived_time():
    row = make_bars(1)[0]
    row["close_time_ms"] = True
    out = normalize_ohlcv([row], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert out["bars"] == []
    assert out["quality"]["rejected"]["malformed"] == 1


@pytest.mark.parametrize(
    ("field", "value", "quality_key"),
    [
        ("quote_volume", True, "invalid_quote_volume"),
        ("quote_volume", float("inf"), "invalid_quote_volume"),
        ("trade_count", 2.5, "invalid_trade_count"),
        ("trade_count", True, "invalid_trade_count"),
        ("taker_buy_base_volume", float("nan"), "invalid_taker_buy_volume"),
        ("taker_buy_base_volume", 1000, "invalid_taker_buy_volume"),
    ],
)
def test_normalizer_preserves_core_bar_but_counts_invalid_optional_fields(field, value, quality_key):
    row = make_bars(1)[0]
    row[field] = value
    out = normalized([row])
    assert len(out["bars"]) == 1
    assert out["bars"][0][field] is None
    assert out["quality"]["rejected"][quality_key] == 1
    assert out["status"] == "partial"


def test_resample_preserves_partial_source_quality_even_when_buckets_are_complete():
    rows = make_bars(6, start=NOW - 6 * MINUTE)
    norm = normalize_ohlcv(rows + [rows[0]], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert norm["status"] == "partial"
    out = resample_ohlcv(norm, base_interval_ms=MINUTE, target_interval_ms=3 * MINUTE)
    assert len(out["bars"]) == 2
    assert out["status"] == "partial"
    assert out["quality"]["source_status"] == "partial"
    assert out["quality"]["source_quality"]["rejected"]["exact_duplicate"] == 1


def test_volume_quality_rejects_out_of_order_timestamped_bars():
    rows = make_bars(3)
    rows.reverse()
    out = analyze_volume_quality(rows)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "bar_timestamps_must_be_strictly_increasing"


def test_volume_quality_marks_untimestamped_legacy_input_unverified():
    out = analyze_volume_quality([{"close": 100, "volume": 10}, {"close": 101, "volume": 12}])
    assert out["status"] == "partial"
    assert out["time_order_verified"] is False
    assert out["time_spacing_verified"] is False



def test_return_risk_rejects_overflowing_adjacent_price_ratio():
    out = analyze_return_risk(
        [1e-308, 1e308], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW - MINUTE, NOW], min_returns=2
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "return_ratio_overflow"


def test_return_risk_keeps_finite_metrics_when_compounded_return_exceeds_float_range():
    out = analyze_return_risk(
        [1e-200, 1.0, 1e200],
        expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW - 2 * MINUTE, NOW - MINUTE, NOW],
        min_returns=2,
    )
    assert out["status"] == "partial"
    assert out["cumulative_return"] is None
    assert "cumulative_return_out_of_float_range" in out["numeric_warnings"]
    assert math.isfinite(out["mean_return"])
    assert math.isfinite(out["volatility_sample"])
    assert math.isfinite(out["max_drawdown"])
    assert all(math.isfinite(x) for x in out["returns"])


def test_return_risk_rejects_string_confidence_without_raising():
    out = analyze_return_risk(
        [100, 101], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW - MINUTE, NOW], confidence="0.95"
    )
    assert out["status"] == "invalid_request"



def test_foundation_pipeline_forwards_trade_identity_and_rejects_mismatch():
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    payload = {
        "bars": make_bars(5), "observed_at_ms": NOW, "interval_ms": MINUTE,
        "instrument": {"venue":"binance","symbol":"BTCUSDT","instrument_type":"spot",
                       "base_asset":"BTC","quote_asset":"USDT"},
        "orderbook": {"timestamp_ms": NOW - 1000, "instrument_identity_key": identity,
                      "bids": [[99, 2]], "asks": [[101, 1]]},
        "microstructure_observed_at_ms": NOW,
        "trades": [{"price": 100, "size": 1, "side": "buy", "timestamp_ms": NOW - 1}],
        "trade_instrument_identity_key": identity,
        "minimum_returns": 2,
    }
    accepted = run_foundation(payload)
    assert accepted["lesson_1_market_structure"]["orderbook"]["observed"] is True
    assert accepted["lesson_1_market_structure"]["trade_flow"]["valid_trade_count"] == 1
    mismatch = run_foundation({**payload, "trade_instrument_identity_key": "coinbase|BTCUSDT|spot|BTC|USDT||"})
    assert mismatch["lesson_1_market_structure"]["trade_flow"]["valid_trade_count"] == 0
    assert mismatch["lesson_1_market_structure"]["trade_flow"]["ignored"]["instrument_mismatch"] == 1


def test_foundation_pipeline_does_not_accept_unidentified_orderbook():
    out = run_foundation({
        "bars": make_bars(5), "observed_at_ms": NOW, "interval_ms": MINUTE,
        "instrument": {"venue":"binance","symbol":"BTCUSDT","instrument_type":"spot",
                       "base_asset":"BTC","quote_asset":"USDT"},
        "orderbook": {"timestamp_ms": NOW - 1000, "bids": [[99, 2]], "asks": [[101, 1]]},
        "microstructure_observed_at_ms": NOW,
        "minimum_returns": 2,
    })
    assert out["lesson_1_market_structure"]["orderbook"]["status"] == "instrument_identity_missing"
    assert out["lesson_1_market_structure"]["orderbook"]["observed"] is False



def test_volume_quality_rejects_mixed_close_timestamp_availability():
    rows = make_bars(3)
    rows[1]["close_time_ms"] = None
    out = analyze_volume_quality(rows)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "mixed_close_timestamp_availability"



def test_candle_geometry_never_emits_infinite_percentages():
    row = {
        "open_time_ms": NOW - MINUTE, "close_time_ms": NOW,
        "open": 1e-308, "high": 1e308, "low": 1e-308, "close": 1e-308,
        "volume": 1.0,
    }
    norm = normalize_ohlcv([row], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    out = analyze_candles(norm)
    candle = out["candles"][0]
    assert out["status"] == "available"
    assert candle["range_pct_of_open"] is None
    assert candle["upper_wick_pct_of_open"] is None
    assert "range_pct_of_open" in candle["invalid_numeric_fields"]
    for value in candle.values():
        if isinstance(value, float):
            assert math.isfinite(value)


def test_candle_geometry_rejects_malformed_normalized_bar_without_raising():
    out = analyze_candles({"status": "available", "bars": [{"open": 100}]})
    assert out["status"] == "invalid_data"
    assert out["candle_count"] == 0
    assert out["candles"] == []



def test_return_risk_cvar_uses_fractional_tail_mass_at_quantile_boundary():
    closes = [100.0, 100.0, 90.0, 72.0, 57.6, 34.56]
    stamps = [NOW - 5 * MINUTE, NOW - 4 * MINUTE, NOW - 3 * MINUTE,
              NOW - 2 * MINUTE, NOW - MINUTE, NOW]
    out = analyze_return_risk(closes, expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=stamps, confidence=0.7, min_returns=2)
    assert out["status"] == "available"
    assert out["historical_var_loss"] == pytest.approx(0.2)
    assert out["historical_cvar_loss"] == pytest.approx((0.4 + 0.5 * 0.2) / 1.5)



def test_return_risk_does_not_round_tiny_positive_price_ratio_to_total_loss():
    out = analyze_return_risk(
        [100.0, 1e-300], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW - MINUTE, NOW], min_returns=2
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "return_ratio_precision_underflow"


def test_return_risk_rejects_price_ratio_that_underflows_to_zero():
    out = analyze_return_risk(
        [1e308, 1e-308], expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=[NOW - MINUTE, NOW], min_returns=2
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "return_ratio_underflow"



def test_volume_quality_preserves_normalizer_partial_status_and_rejects_gaps():
    rows = make_bars(5)
    rows.pop(2)
    norm = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert norm["status"] == "partial"
    out = analyze_volume_quality(norm)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "upstream_candle_gap"
    assert out["time_integrity"]["gap_count"] == 1


def test_volume_quality_preserves_partial_status_without_bridging_known_gap():
    rows = make_bars(5)
    rows.append(rows[0])
    norm = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert norm["status"] == "partial"
    assert norm["quality"]["gap_count"] == 0
    out = analyze_volume_quality(norm)
    assert out["status"] == "partial"
    assert out["time_integrity"]["rejected"]["exact_duplicate"] == 1


def test_volume_quality_does_not_skip_bad_timestamped_rows():
    rows = make_bars(3)
    rows[1]["close"] = float("nan")
    out = analyze_volume_quality(rows)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "timestamped_bar_failed_value_validation"
    assert out["invalid_bar_count"] == 1



def test_volume_quality_does_not_compare_missing_price_return_after_numeric_overflow():
    rows = [
        {"open_time_ms": NOW - 2 * MINUTE, "close_time_ms": NOW - MINUTE,
         "close": 1e-308, "volume": 100},
        {"open_time_ms": NOW - MINUTE, "close_time_ms": NOW,
         "close": 1e308, "volume": 50},
    ]
    out = analyze_volume_quality(rows, baseline_window=2)
    assert out["status"] == "partial"
    assert out["time_order_verified"] is True
    assert out["time_spacing_verified"] is False
    assert out["latest_price_return"] is None
    assert out["price_volume_divergence"] is None
    assert "latest_price_return" in out["invalid_numeric_outputs"]



def test_resample_rejects_unknown_normalizer_status():
    out = resample_ohlcv(
        {"status": "mystery", "bars": make_bars(3), "quality": {}},
        base_interval_ms=MINUTE, target_interval_ms=3 * MINUTE,
    )
    assert out["status"] == "invalid_input"
    assert out["reason"] == "source_normalization_not_usable"


def test_volume_quality_rejects_unknown_normalizer_status():
    out = analyze_volume_quality({"status": "mystery", "bars": make_bars(3), "quality": {}})
    assert out["status"] == "invalid_input"
    assert out["reason"] == "source_normalization_not_usable"



@pytest.mark.parametrize("interval_value", [float(MINUTE), str(MINUTE)])
def test_foundation_pipeline_uses_normalized_integer_interval_consistently(interval_value):
    out = run_foundation({
        "bars": make_bars(12), "observed_at_ms": NOW, "interval_ms": interval_value,
        "minimum_returns": 2, "swing_left_bars": 1, "swing_right_bars": 1,
        "target_interval_ms": 5 * MINUTE,
    })
    assert out["normalization"]["status"] == "available"
    assert out["lesson_5_trend_structure"]["interval_integrity"] is True
    assert out["lesson_5_trend_structure"]["expected_interval_ms"] == MINUTE
    assert out["resampled"]["status"] == "partial" or out["resampled"]["status"] == "available"


def test_foundation_pipeline_does_not_use_coerced_invalid_instrument_for_liquidity_provenance():
    fake_identity = "true|BTCUSDT|spot|BTC|USDT||"
    out = run_foundation({
        "bars": make_bars(4), "observed_at_ms": NOW, "interval_ms": MINUTE,
        "minimum_returns": 2,
        "instrument": {"venue": True, "symbol": "BTCUSDT", "instrument_type": "spot",
                       "base_asset": "BTC", "quote_asset": "USDT"},
        "spread_bps": 1.0, "bid_depth_quote": 100, "ask_depth_quote": 90,
        "liquidity_evidence": {"source": "fake_adapter", "instrument_identity_key": fake_identity,
                               "timestamp_ms": NOW - 1000, "received_at_ms": NOW - 500},
    })
    volume = out["lesson_4_volume_quality"]
    assert volume["liquidity_provenance_status"] == "missing_context"
    assert volume["spread_bps"] is None
    assert volume["bid_depth_quote"] is None
    assert volume["ask_depth_quote"] is None



def test_return_risk_snaps_float_noise_when_tail_mass_is_exact_integer():
    returns = [-0.9, -0.8, -0.7, -0.6, -0.5] + [0.0] * 95
    closes = [100.0]
    for value in returns:
        closes.append(closes[-1] * (1.0 + value))
    stamps = [NOW - (100 - i) * MINUTE for i in range(101)]
    out = analyze_return_risk(closes, expected_interval_ms=MINUTE, observed_at_ms=NOW, timestamps_ms=stamps, confidence=0.95, min_returns=100)
    assert out["status"] == "available"
    assert out["cvar_tail_mass"] == 5.0
    assert out["historical_cvar_loss"] == pytest.approx(0.7)



def test_return_risk_rejects_missing_expected_interval():
    out = analyze_return_risk([100, 101], observed_at_ms=NOW, timestamps_ms=[NOW - MINUTE, NOW])
    assert out["status"] == "invalid_request"
    assert out["reason"] == "positive_expected_interval_required"


def test_return_risk_rejects_timestamp_gap_even_when_order_is_increasing():
    out = analyze_return_risk(
        [100, 101, 102],
        observed_at_ms=NOW, timestamps_ms=[NOW - 3 * MINUTE, NOW - 2 * MINUTE, NOW],
        expected_interval_ms=MINUTE,
        min_returns=2,
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "timestamps_must_match_expected_interval"


def test_return_risk_reports_uniform_spacing_verification():
    out = analyze_return_risk(
        [100, 101, 102],
        observed_at_ms=NOW, timestamps_ms=[NOW - 2 * MINUTE, NOW - MINUTE, NOW],
        expected_interval_ms=MINUTE,
        min_returns=2,
    )
    assert out["status"] == "available"
    assert out["timestamp_order_verified"] is True
    assert out["timestamp_spacing_verified"] is True
    assert out["expected_interval_ms"] == MINUTE



def test_candle_geometry_rejects_negative_volume_in_forged_normalized_input():
    row = make_bars(1)[0]
    row["volume"] = -1
    out = analyze_candles({"status": "available", "bars": [row], "quality": {
        "expected_interval_ms": MINUTE, "observed_at_ms": NOW, "require_closed": True}})
    assert out["status"] == "invalid_data"
    assert out["reason"] == "bar_0_failed_candle_validation"


def test_candle_geometry_rejects_overlapping_normalized_candle_windows():
    rows = make_bars(2)
    rows[1]["open_time_ms"] = rows[0]["open_time_ms"] + 30_000
    rows[1]["close_time_ms"] = rows[1]["open_time_ms"] + MINUTE
    out = analyze_candles({"status": "partial", "bars": rows, "quality": {
        "observed_at_ms": NOW, "require_closed": True}})
    assert out["status"] == "invalid_data"
    assert out["reason"] == "overlapping_candle_windows"


def test_candle_geometry_rejects_normalized_bar_interval_mismatch():
    row = make_bars(1)[0]
    row["close_time_ms"] = row["open_time_ms"] + MINUTE // 2
    out = analyze_candles({"status": "available", "bars": [row],
                           "quality": {"expected_interval_ms": MINUTE, "observed_at_ms": NOW, "require_closed": True}})
    assert out["status"] == "invalid_data"
    assert out["reason"] == "bar_0_interval_mismatch"



def test_resample_rejects_malformed_source_bar_instead_of_raising():
    out = resample_ohlcv(
        {"status": "available", "bars": [{"open_time_ms": NOW}], "quality": {"expected_interval_ms": MINUTE, "observed_at_ms": NOW, "require_closed": True}},
        base_interval_ms=MINUTE, target_interval_ms=5 * MINUTE,
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "source_bar_0_failed_validation"


def test_resample_normalizes_integral_timestamp_strings_before_grouping():
    rows = make_bars(5, start=NOW - 5 * MINUTE)
    rows = [{**row, "open_time_ms": str(row["open_time_ms"]),
             "close_time_ms": str(row["close_time_ms"])} for row in rows]
    norm = {"status": "available", "bars": rows, "quality": {"expected_interval_ms": MINUTE, "observed_at_ms": NOW, "require_closed": True}}
    out = resample_ohlcv(norm, base_interval_ms=MINUTE, target_interval_ms=5 * MINUTE)
    assert out["status"] == "available"
    assert len(out["bars"]) == 1
    assert out["bars"][0]["open_time_ms"] == NOW - 5 * MINUTE


def test_resample_rejects_duplicate_or_overlapping_source_candles():
    rows = make_bars(5, start=NOW - 5 * MINUTE)
    duplicate = rows + [dict(rows[0])]
    out = resample_ohlcv(
        {"status": "available", "bars": duplicate, "quality": {"expected_interval_ms": MINUTE, "observed_at_ms": NOW, "require_closed": True}},
        base_interval_ms=MINUTE, target_interval_ms=5 * MINUTE,
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "source_open_timestamps_not_increasing"

    overlapping = make_bars(5, start=NOW - 5 * MINUTE)
    overlapping[1]["open_time_ms"] -= 30_000
    overlapping[1]["close_time_ms"] = overlapping[1]["open_time_ms"] + MINUTE
    out = resample_ohlcv(
        {"status": "partial", "bars": overlapping, "quality": {"observed_at_ms": NOW, "require_closed": True}},
        base_interval_ms=MINUTE, target_interval_ms=5 * MINUTE,
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "overlapping_source_candles"


def test_resample_rejects_source_candles_with_wrong_duration():
    rows = make_bars(5, start=NOW - 5 * MINUTE)
    rows[2]["close_time_ms"] -= 1
    out = resample_ohlcv(
        {"status": "available", "bars": rows, "quality": {"expected_interval_ms": MINUTE,
         "observed_at_ms": NOW, "require_closed": True}},
        base_interval_ms=MINUTE, target_interval_ms=5 * MINUTE,
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "source_bar_2_failed_validation"



def test_normalizer_converts_inclusive_provider_close_to_exclusive_boundary():
    row = make_bars(1)[0]
    row["close_time_ms"] -= 1
    out = normalize_ohlcv(
        [row], observed_at_ms=NOW, expected_interval_ms=MINUTE,
        close_time_semantics="inclusive",
    )
    assert out["status"] == "available"
    assert out["bars"][0]["close_time_ms"] == row["open_time_ms"] + MINUTE
    assert out["quality"]["close_time_semantics_input"] == "inclusive"
    assert out["quality"]["close_time_semantics_output"] == "exclusive"


def test_normalizer_rejects_unknown_close_time_semantics():
    out = normalize_ohlcv(
        make_bars(2), observed_at_ms=NOW, expected_interval_ms=MINUTE,
        close_time_semantics="automatic",
    )
    assert out["status"] == "invalid_request"
    assert out["quality"]["reason"] == "invalid_time_interval_or_close_time_semantics"


def test_candle_geometry_preserves_real_gap_but_rejects_forged_gap_metadata():
    rows = make_bars(4)
    rows.pop(2)
    normalized_rows = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert normalized_rows["status"] == "partial"
    candle_output = analyze_candles(normalized_rows)
    assert candle_output["status"] == "partial"
    assert candle_output["candle_count"] == 3

    forged = {**normalized_rows, "status": "available",
              "quality": {**normalized_rows["quality"], "gap_count": 0, "gaps": []}}
    rejected = analyze_candles(forged)
    assert rejected["status"] == "invalid_data"
    assert rejected["reason"] == "normalization_gap_metadata_mismatch"


def test_resample_rejects_excessive_aggregation_factor():
    out = resample_ohlcv(
        normalized(make_bars(2)),
        base_interval_ms=MINUTE,
        target_interval_ms=10_001 * MINUTE,
    )
    assert out["status"] == "invalid_request"
    assert out["reason"] == "resample_factor_exceeds_safe_limit"


def test_volume_quality_requires_closed_time_proof_for_raw_timestamped_bars():
    rows = [
        {"open_time_ms": NOW - 3 * MINUTE, "close_time_ms": NOW - 2 * MINUTE,
         "close": 100, "volume": 10},
        {"open_time_ms": NOW - 2 * MINUTE, "close_time_ms": NOW - MINUTE,
         "close": 100.5, "volume": 11},
        {"open_time_ms": NOW - MINUTE, "close_time_ms": NOW,
         "close": 101, "volume": 12},
    ]
    checked = analyze_volume_quality(
        rows, baseline_window=2, observed_at_ms=NOW, expected_interval_ms=MINUTE,
    )
    assert checked["status"] == "available"
    assert checked["closed_bars_verified"] is True
    assert checked["time_spacing_verified"] is True

    unclosed_rows = [rows[0], rows[1], {**rows[2], "close_time_ms": NOW + 1}]
    rejected = analyze_volume_quality(
        unclosed_rows, baseline_window=2,
        observed_at_ms=NOW, expected_interval_ms=MINUTE,
    )
    assert rejected["status"] == "invalid_data"
    assert rejected["reason"] == "bar_timestamp_after_observation"


def test_foundation_execution_status_includes_resampling_result():
    out = run_foundation({
        "bars": make_bars(6, start=NOW - 6 * MINUTE),
        "observed_at_ms": NOW, "interval_ms": MINUTE,
        "minimum_returns": 2, "volume_baseline_window": 2,
        "swing_left_bars": 1, "swing_right_bars": 1,
        "target_interval_ms": 3 * MINUTE,
    })
    assert out["lesson_statuses"]["resampling"] == out["resampled"]["status"]
    assert out["real_orders_enabled"] is False
    assert out["score_1_to_10"] is None



def test_resampler_rejects_forged_no_gap_metadata_when_source_timestamps_have_gap():
    rows = make_bars(6, start=NOW - 6 * MINUTE)
    rows.pop(2)
    forged = {
        "status": "available",
        "bars": rows,
        "quality": {
            "observed_at_ms": NOW, "require_closed": True,
            "expected_interval_ms": MINUTE, "gap_count": 0, "gaps": [],
            "rejected": {},
        },
    }
    out = resample_ohlcv(forged, base_interval_ms=MINUTE, target_interval_ms=3 * MINUTE)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "normalization_status_conflicts_with_quality_metadata" or (
        out["reason"] == "normalization_gap_metadata_mismatch"
    )


def test_resampler_rejects_irregular_gap_not_multiple_of_base_interval():
    rows = make_bars(5, start=NOW - 5 * MINUTE)
    rows[3]["open_time_ms"] += 30_000
    rows[3]["close_time_ms"] += 30_000
    normalized_rows = normalize_ohlcv(
        rows, observed_at_ms=NOW, expected_interval_ms=MINUTE,
    )
    assert normalized_rows["status"] == "partial"
    out = resample_ohlcv(
        normalized_rows, base_interval_ms=MINUTE, target_interval_ms=2 * MINUTE,
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] in ("source_bar_3_failed_validation", "irregular_source_interval_gap")


def test_candle_geometry_rejects_available_status_with_rejected_bar_metadata():
    rows = make_bars(2)
    normalized_rows = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    forged = {
        **normalized_rows, "status": "available",
        "quality": {
            **normalized_rows["quality"],
            "rejected": {**normalized_rows["quality"]["rejected"], "malformed": 1},
        },
    }
    out = analyze_candles(forged)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "normalization_status_conflicts_with_quality_metadata"



def test_return_risk_rejects_close_timestamp_after_observation_time():
    out = analyze_return_risk(
        [100, 101], timestamps_ms=[NOW, NOW + MINUTE],
        expected_interval_ms=MINUTE, observed_at_ms=NOW, min_returns=2,
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "timestamp_after_observation"


def test_return_risk_requires_explicit_observation_time():
    out = analyze_return_risk(
        [100, 101], timestamps_ms=[NOW - MINUTE, NOW],
        expected_interval_ms=MINUTE, min_returns=2,
    )
    assert out["status"] == "invalid_request"
    assert out["reason"] == "positive_observation_time_required"


def test_return_risk_reports_point_in_time_validation():
    out = analyze_return_risk(
        [100, 101, 102], timestamps_ms=[NOW - 2 * MINUTE, NOW - MINUTE, NOW],
        expected_interval_ms=MINUTE, observed_at_ms=NOW, min_returns=2,
    )
    assert out["status"] == "available"
    assert out["point_in_time_verified"] is True
    assert out["observation_time_ms"] == NOW



def test_candle_geometry_rejects_forged_gap_details_even_when_gap_count_matches():
    rows = make_bars(5)
    rows.pop(2)
    normalized_rows = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    forged_quality = {
        **normalized_rows["quality"],
        "gaps": [{**normalized_rows["quality"]["gaps"][0],
                  "before_ms": normalized_rows["quality"]["gaps"][0]["before_ms"] + MINUTE}],
    }
    out = analyze_candles({**normalized_rows, "quality": forged_quality})
    assert out["status"] == "invalid_data"
    assert out["reason"] == "normalization_gap_metadata_mismatch"


def test_resampler_rejects_forged_gap_details_even_when_gap_count_matches():
    rows = make_bars(6, start=NOW - 6 * MINUTE)
    rows.pop(2)
    normalized_rows = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    forged_quality = {
        **normalized_rows["quality"],
        "gaps": [{**normalized_rows["quality"]["gaps"][0],
                  "after_ms": normalized_rows["quality"]["gaps"][0]["after_ms"] - MINUTE}],
    }
    out = resample_ohlcv(
        {**normalized_rows, "quality": forged_quality},
        base_interval_ms=MINUTE, target_interval_ms=3 * MINUTE,
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "normalization_gap_metadata_mismatch"



def test_volume_quality_validates_normalizer_rejection_metadata_and_quote_baseline():
    rows = make_bars(5)
    norm = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    out = analyze_volume_quality(norm, baseline_window=3)
    assert out["status"] == "available"
    assert out["baseline_complete"] is True
    assert out["quote_baseline_complete"] is True
    assert out["quote_baseline_sample_count"] == 3

    forged = {
        **norm, "status": "available",
        "quality": {
            **norm["quality"],
            "rejected": {**norm["quality"]["rejected"], "malformed": 1},
        },
    }
    rejected = analyze_volume_quality(forged, baseline_window=3)
    assert rejected["status"] == "invalid_data"
    assert rejected["reason"] == "normalization_status_conflicts_with_quality_metadata"



def test_normalizer_preserves_and_checks_explicit_buy_sell_volumes_and_counts():
    row = make_bars(1)[0]
    row.update({
        "taker_buy_base_volume": 6.0,
        "taker_sell_base_volume": 4.0,
        "buy_trade_count": 3,
        "sell_trade_count": 2,
    })
    normalized_rows = normalize_ohlcv([row], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert normalized_rows["bars"][0]["taker_sell_base_volume"] == 4.0
    assert normalized_rows["bars"][0]["buy_trade_count"] == 3
    assert normalized_rows["bars"][0]["sell_trade_count"] == 2

    bad_volume = dict(row, taker_sell_base_volume=3.0)
    rejected_volume = normalize_ohlcv([bad_volume], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert rejected_volume["status"] == "partial"
    assert rejected_volume["quality"]["rejected"]["invalid_side_volume"] == 1
    assert "taker_sell_base_volume" not in rejected_volume["bars"][0]

    bad_counts = dict(row, sell_trade_count=1)
    rejected_counts = normalize_ohlcv([bad_counts], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert rejected_counts["status"] == "partial"
    assert rejected_counts["quality"]["rejected"]["invalid_side_trade_count"] == 1
    assert "buy_trade_count" not in rejected_counts["bars"][0]
    assert "sell_trade_count" not in rejected_counts["bars"][0]


def test_resample_preserves_and_aggregates_explicit_side_volumes_and_counts():
    rows = make_bars(6, start=NOW - 6 * MINUTE)
    for index, row in enumerate(rows):
        row["taker_buy_base_volume"] = row["volume"] * 0.6
        row["taker_sell_base_volume"] = row["volume"] * 0.4
        row["buy_trade_count"] = 2 + index
        row["sell_trade_count"] = row["trade_count"] - row["buy_trade_count"]
    normalized_rows = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert normalized_rows["status"] == "available"
    resampled = resample_ohlcv(normalized_rows, base_interval_ms=MINUTE, target_interval_ms=3 * MINUTE)
    assert resampled["status"] == "available"
    first = resampled["bars"][0]
    expected_buy = sum(row["taker_buy_base_volume"] for row in rows[:3])
    expected_sell = sum(row["taker_sell_base_volume"] for row in rows[:3])
    assert math.isclose(first["taker_buy_base_volume"], expected_buy, rel_tol=0.0, abs_tol=1e-12)
    assert math.isclose(first["taker_sell_base_volume"], expected_sell, rel_tol=0.0, abs_tol=1e-12)
    assert first["buy_trade_count"] == sum(row["buy_trade_count"] for row in rows[:3])
    assert first["sell_trade_count"] == sum(row["sell_trade_count"] for row in rows[:3])
    assert first["buy_trade_count"] + first["sell_trade_count"] == first["trade_count"]
    assert math.isclose(first["taker_buy_base_volume"] + first["taker_sell_base_volume"], first["volume"], rel_tol=1e-10)


def test_lesson4_reports_explicit_sell_volume_and_side_trade_counts():
    rows = make_bars(25)
    for index, row in enumerate(rows):
        row["taker_buy_base_volume"] = row["volume"] * 0.6
        row["taker_sell_base_volume"] = row["volume"] * 0.4
        row["buy_trade_count"] = 2 + index
        row["sell_trade_count"] = row["trade_count"] - row["buy_trade_count"]
    normalized_rows = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    result = analyze_volume_quality(normalized_rows, baseline_window=20)
    last = rows[-1]
    assert result["status"] == "available"
    assert result["latest_buy_trade_count"] == last["buy_trade_count"]
    assert result["latest_sell_trade_count"] == last["sell_trade_count"]
    assert result["buy_sell_trade_count_component_status"] == "available"
    assert result["buy_sell_trade_count_coverage"] == 1.0
    assert result["taker_sell_volume_source"] == "provided"
    assert result["explicit_taker_sell_volume_coverage"] == 1.0
    assert math.isclose(result["latest_taker_sell_base_volume"], last["taker_sell_base_volume"], rel_tol=0.0, abs_tol=1e-12)


def test_lesson4_marks_partial_explicit_side_metadata_incomplete():
    rows = make_bars(25)
    for index, row in enumerate(rows):
        row["taker_buy_base_volume"] = row["volume"] * 0.6
        row["buy_trade_count"] = 2 + index
        row["sell_trade_count"] = row["trade_count"] - row["buy_trade_count"]
        if index > 0:
            row["taker_sell_base_volume"] = row["volume"] * 0.4
    normalized_rows = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    result = analyze_volume_quality(normalized_rows, baseline_window=20)
    assert result["status"] == "partial"
    assert result["taker_sell_volume_source"] == "provided"
    assert result["explicit_taker_sell_volume_coverage"] < 1.0
    assert result["taker_flow_component_status"] == "partial"
    assert result["buy_sell_trade_count_component_status"] == "available"


def test_normalizer_rejects_sell_volume_without_buy_volume_without_crashing():
    row = make_bars(1)[0]
    row["taker_sell_base_volume"] = row["volume"] * 0.4
    result = normalize_ohlcv([row], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert result["status"] == "partial"
    assert result["quality"]["rejected"]["invalid_side_volume"] == 1
    assert "taker_sell_base_volume" not in result["bars"][0]


def test_normalizer_without_interval_is_partial_and_never_claims_spacing_verified():
    out = normalize_ohlcv(make_bars(4), observed_at_ms=NOW)
    assert out["status"] == "partial"
    assert out["quality"]["interval_spacing_verified"] is False
    candles = analyze_candles(out)
    assert candles["status"] == "partial"
    volume = analyze_volume_quality(out, baseline_window=2)
    assert volume["status"] == "partial"
    assert volume["time_spacing_verified"] is False

def test_lesson_1_runs_independently_when_ohlcv_bars_are_missing():
    instrument = {
        "venue": "binance", "symbol": "BTCUSDT", "instrument_type": "spot",
        "base_asset": "BTC", "quote_asset": "USDT",
    }
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    orderbook = {
        "timestamp_ms": NOW - 100,
        "instrument_identity_key": identity,
        "bids": [[99.0, 2.0], [98.0, 1.0]],
        "asks": [[101.0, 1.0], [102.0, 2.0]],
    }
    out = run_foundation({
        "observed_at_ms": NOW,
        "interval_ms": MINUTE,
        "instrument": instrument,
        "orderbook": orderbook,
        "microstructure_observed_at_ms": NOW,
    })
    assert out["status"] == "invalid_input"
    assert out["lesson_1_market_structure"]["status"] == "ok"
    assert out["lesson_1_market_structure"]["orderbook"]["status"] == "available"
    assert out["lesson_1_market_structure"]["score"] is None
    assert out["lesson_1_market_structure"]["entry_ready"] is False

def test_normalizer_rejects_explicit_null_close_time_instead_of_deriving_it():
    row = make_bars(1)[0]
    row["close_time_ms"] = None
    out = normalize_ohlcv([row], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert out["bars"] == []
    assert out["status"] == "invalid_data"
    assert out["quality"]["rejected"]["malformed"] == 1
    assert out["quality"]["rejected"]["close_time_unknown"] == 0


def test_normalizer_derives_close_time_only_when_field_is_absent():
    row = make_bars(1)[0]
    row.pop("close_time_ms")
    out = normalize_ohlcv([row], observed_at_ms=NOW, expected_interval_ms=MINUTE)
    assert len(out["bars"]) == 1
    assert out["bars"][0]["close_time_ms"] == row["open_time_ms"] + MINUTE
    assert out["status"] == "available"



def test_return_risk_reports_partial_when_any_required_metric_is_unavailable():
    out = analyze_return_risk(
        [1e-200, 1.0, 1e200],
        expected_interval_ms=MINUTE, observed_at_ms=NOW,
        timestamps_ms=[NOW - 2 * MINUTE, NOW - MINUTE, NOW],
        min_returns=2,
    )
    assert out["status"] == "partial"
    assert out["score"] is None
    assert out["trade_instruction"] is None
    assert out["cumulative_return"] is None
    assert out["numeric_warnings"]



def test_lesson_3_historical_btc_may_2021_selloff_sample():
    # Daily UTC BTC/USD closes for May 1-31, 2021.
    # Source: OpenBitcoin historical May 2021 price calendar.
    closes = [
        57852, 56623, 57222, 53237, 57510, 56447, 57382, 58985,
        58305, 55881, 56764, 49387, 49695, 49880, 46709, 46445,
        43593, 42878, 36780, 40641, 37335, 37501, 34707, 38840,
        38398, 39310, 38503, 35692, 34632, 35678, 37341,
    ]
    day_ms = 86_400_000
    first_close = int(datetime(2021, 5, 2, tzinfo=timezone.utc).timestamp() * 1000)
    timestamps = [first_close + i * day_ms for i in range(len(closes))]

    out = analyze_return_risk(
        closes,
        timestamps_ms=timestamps,
        expected_interval_ms=day_ms,
        observed_at_ms=timestamps[-1],
        min_returns=2,
    )

    assert out["status"] == "available"
    assert out["sample_size"] == 30
    assert out["timestamp_order_verified"] is True
    assert out["timestamp_spacing_verified"] is True
    assert out["point_in_time_verified"] is True
    assert math.isclose(out["cumulative_return"], -0.3545426260, rel_tol=0, abs_tol=1e-9)
    assert math.isclose(out["max_drawdown"], 0.4128676782, rel_tol=0, abs_tol=1e-9)
    assert out["score"] is None
    assert out["trade_instruction"] is None



def test_lesson_3_official_binance_btcusdt_may_2021_ohlcv_archive():
    archive_path = os.environ.get("STORM_GENESIS_BTCUSDT_OHLCV_ZIP")
    if not archive_path:
        pytest.skip("official historical Binance archive is supplied by the dedicated CI job")
    archive = Path(archive_path)
    assert archive.is_file(), f"historical archive not found: {archive}"

    with zipfile.ZipFile(archive) as bundle:
        csv_names = [name for name in bundle.namelist() if name.lower().endswith(".csv")]
        assert len(csv_names) == 1
        with bundle.open(csv_names[0]) as raw:
            rows = list(csv.reader(line.decode("utf-8") for line in raw))

    assert len(rows) == 31, "May 2021 daily BTCUSDT archive must contain 31 candles"
    bars = []
    for row in rows:
        assert len(row) >= 12, "Binance Spot kline row must contain the documented 12 columns"
        bars.append({
            "open_time_ms": int(row[0]),
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
            "close_time_ms": int(row[6]),
            "quote_volume": float(row[7]),
            "trade_count": int(row[8]),
            "taker_buy_base_volume": float(row[9]),
        })

    day_ms = 86_400_000
    first_day = int(datetime(2021, 5, 1, tzinfo=timezone.utc).timestamp() * 1000)
    assert bars[0]["open_time_ms"] == first_day
    assert bars[-1]["open_time_ms"] == first_day + 30 * day_ms
    observed_at_ms = bars[-1]["close_time_ms"] + 1

    normalized = normalize_ohlcv(
        bars,
        observed_at_ms=observed_at_ms,
        expected_interval_ms=day_ms,
        require_closed=True,
        close_time_semantics="inclusive",
    )
    assert normalized["status"] == "available"
    assert len(normalized["bars"]) == 31
    assert normalized["quality"]["gap_count"] == 0
    assert normalized["quality"]["rejected"]["malformed"] == 0
    assert normalized["quality"]["rejected"]["invalid_ohlc"] == 0
    assert normalized["quality"]["rejected"]["invalid_volume"] == 0
    assert normalized["bars"][-1]["close_time_ms"] == observed_at_ms

    out = run_foundation({
        "bars": bars,
        "observed_at_ms": observed_at_ms,
        "interval_ms": day_ms,
        "close_time_semantics": "inclusive",
        "minimum_returns": 2,
        "volume_baseline_window": 2,
        "swing_left_bars": 1,
        "swing_right_bars": 1,
    })
    assert out["normalization"]["status"] == "available"
    assert out["lesson_3_returns_risk"]["status"] == "available"
    assert out["lesson_3_returns_risk"]["sample_size"] == 30
    assert out["lesson_3_returns_risk"]["timestamp_spacing_verified"] is True
    assert out["lesson_3_returns_risk"]["point_in_time_verified"] is True
    volume = out["lesson_4_volume_quality"]
    assert volume["status"] == "available"
    assert volume["time_order_verified"] is True
    assert volume["time_spacing_verified"] is True
    assert volume["closed_bars_verified"] is True
    assert volume["expected_interval_ms"] == day_ms
    assert volume["baseline_complete"] is True
    assert volume["relative_volume"] is not None
    assert math.isfinite(volume["relative_volume"])
    assert volume["quote_component_status"] == "available"
    assert volume["relative_quote_volume"] is not None
    assert out["score_1_to_10"] is None
    assert out["real_orders_enabled"] is False



@pytest.mark.parametrize(
    ("env_name", "month_start", "expected_rows", "regime"),
    [
        ("STORM_GENESIS_BTCUSDT_2020_03_ZIP", "2020-03-01", 31, "covid_crash"),
        ("STORM_GENESIS_BTCUSDT_2022_06_ZIP", "2022-06-01", 30, "bear_market"),
        ("STORM_GENESIS_BTCUSDT_2024_03_ZIP", "2024-03-01", 31, "bull_market"),
    ],
)
def test_lesson_3_historical_binance_ohlcv_across_market_regimes(
    env_name, month_start, expected_rows, regime,
):
    archive_path = os.environ.get(env_name)
    if not archive_path:
        pytest.skip(f"official historical archive is supplied by CI: {env_name}")
    archive = Path(archive_path)
    assert archive.is_file(), f"historical archive not found: {archive}"

    with zipfile.ZipFile(archive) as bundle:
        csv_names = [name for name in bundle.namelist() if name.lower().endswith(".csv")]
        assert len(csv_names) == 1
        with bundle.open(csv_names[0]) as raw:
            rows = list(csv.reader(line.decode("utf-8") for line in raw))

    assert len(rows) == expected_rows, f"{regime}: unexpected daily candle count"
    bars = []
    for row in rows:
        assert len(row) >= 12
        bars.append({
            "open_time_ms": int(row[0]), "open": float(row[1]),
            "high": float(row[2]), "low": float(row[3]),
            "close": float(row[4]), "volume": float(row[5]),
            "close_time_ms": int(row[6]), "quote_volume": float(row[7]),
            "trade_count": int(row[8]), "taker_buy_base_volume": float(row[9]),
        })

    start_ms = int(datetime.fromisoformat(month_start).replace(tzinfo=timezone.utc).timestamp() * 1000)
    day_ms = 86_400_000
    assert bars[0]["open_time_ms"] == start_ms
    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == day_ms
        for previous, current in zip(bars, bars[1:])
    )
    observed_at_ms = bars[-1]["close_time_ms"] + 1

    normalized_rows = normalize_ohlcv(
        bars, observed_at_ms=observed_at_ms, expected_interval_ms=day_ms,
        require_closed=True, close_time_semantics="inclusive",
    )
    assert normalized_rows["status"] == "available"
    assert len(normalized_rows["bars"]) == expected_rows
    assert normalized_rows["quality"]["gap_count"] == 0
    assert not any(normalized_rows["quality"]["rejected"].values())

    result = run_foundation({
        "bars": bars, "observed_at_ms": observed_at_ms, "interval_ms": day_ms,
        "close_time_semantics": "inclusive", "minimum_returns": 2,
        "volume_baseline_window": 2, "swing_left_bars": 1, "swing_right_bars": 1,
    })
    risk = result["lesson_3_returns_risk"]
    assert risk["status"] == "available"
    assert risk["sample_size"] == expected_rows - 1
    assert risk["timestamp_spacing_verified"] is True
    volume = result["lesson_4_volume_quality"]
    assert volume["status"] == "available", f"{regime}: {volume}"
    assert volume["time_order_verified"] is True
    assert volume["time_spacing_verified"] is True
    assert volume["closed_bars_verified"] is True
    assert volume["expected_interval_ms"] == day_ms
    assert volume["baseline_complete"] is True
    assert volume["relative_volume"] is not None
    assert math.isfinite(volume["relative_volume"])
    assert volume["quote_component_status"] == "available"
    assert volume["relative_quote_volume"] is not None
    assert math.isfinite(volume["relative_quote_volume"])
    assert volume["liquidity_component_status"] == "not_supplied"
    assert risk["point_in_time_verified"] is True
    assert risk["score"] is None
    assert risk["trade_instruction"] is None
    assert result["score_1_to_10"] is None
    assert result["real_orders_enabled"] is False



def test_volume_quality_overflowing_required_ratios_cannot_be_available():
    rows = make_bars(22)
    for row in rows[:-1]:
        row["volume"] = 1e-308
    rows[-1]["volume"] = 1e308

    out = analyze_volume_quality(
        rows,
        baseline_window=20,
        observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["status"] == "partial"
    assert "relative_volume" in out["invalid_numeric_outputs"]
    assert "volume_change" in out["invalid_numeric_outputs"]
    assert "relative_volume" in out["required_metric_missing"]
    assert "volume_change" in out["required_metric_missing"]
    assert out["score"] is None


def test_volume_quality_zero_volume_baseline_cannot_claim_complete_relative_volume():
    rows = make_bars(22)
    for row in rows[:-1]:
        row["volume"] = 0.0

    out = analyze_volume_quality(
        rows,
        baseline_window=20,
        observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["baseline_complete"] is True
    assert out["relative_volume"] is None
    assert out["status"] == "partial"
    assert "relative_volume_denominator_nonpositive" in out["invalid_numeric_outputs"]


def test_volume_quality_partially_missing_quote_baseline_is_explicit_and_partial():
    rows = make_bars(22)
    for row in rows[2:5]:
        row.pop("quote_volume")

    out = analyze_volume_quality(
        rows,
        baseline_window=20,
        observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["quote_component_status"] == "partial"
    assert out["quote_baseline_complete"] is False
    assert out["status"] == "partial"


def test_volume_quality_invalid_optional_liquidity_value_is_not_full_available():
    rows = make_bars(22)
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    evidence = {
        "source": "historical-fixture-provider",
        "instrument_identity_key": identity,
        "timestamp_ms": NOW - 1000,
        "received_at_ms": NOW - 500,
    }
    out = analyze_volume_quality(
        rows,
        baseline_window=20,
        observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
        instrument_identity_key=identity,
        spread_bps=-1,
        bid_depth_quote=1000,
        ask_depth_quote=900,
        liquidity_evidence=evidence,
    )

    assert out["liquidity_provenance_status"] == "validated"
    assert out["liquidity_component_status"] == "partial"
    assert out["invalid_liquidity_fields"] == ["spread_bps"]
    assert out["status"] == "partial"


def test_volume_quality_supplied_liquidity_without_provenance_is_partial():
    rows = make_bars(22)
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    out = analyze_volume_quality(
        rows,
        baseline_window=20,
        observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
        instrument_identity_key=identity,
        spread_bps=2.0,
        bid_depth_quote=1000,
    )

    assert out["liquidity_provenance_status"] == "missing"
    assert out["liquidity_component_status"] == "unavailable"
    assert out["spread_bps"] is None
    assert out["status"] == "partial"



def test_volume_quality_zero_quote_baseline_is_not_reported_as_quote_available():
    rows = make_bars(22)
    for row in rows:
        row["volume"] = 0.0
        row["quote_volume"] = 0.0
        row["trade_count"] = 0
        row["taker_buy_base_volume"] = 0.0

    out = analyze_volume_quality(
        rows,
        baseline_window=20,
        observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["quote_baseline_complete"] is True
    assert out["relative_quote_volume"] is None
    assert out["quote_component_status"] == "partial"
    assert "relative_quote_volume_denominator_nonpositive" in out["invalid_numeric_outputs"]
    assert out["status"] == "partial"


def test_volume_quality_one_sided_depth_is_partial_not_available():
    rows = make_bars(22)
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    evidence = {
        "source": "historical-orderbook-fixture",
        "instrument_identity_key": identity,
        "timestamp_ms": NOW - 1000,
        "received_at_ms": NOW - 500,
    }
    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE, instrument_identity_key=identity,
        bid_depth_quote=1000, liquidity_evidence=evidence,
    )

    assert out["liquidity_provenance_status"] == "validated"
    assert out["bid_depth_quote"] == 1000
    assert out["ask_depth_quote"] is None
    assert out["depth_imbalance"] is None
    assert out["depth_component_status"] == "partial"
    assert out["liquidity_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_two_sided_zero_depth_has_no_imbalance_and_is_partial():
    rows = make_bars(22)
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    evidence = {
        "source": "historical-orderbook-fixture",
        "instrument_identity_key": identity,
        "timestamp_ms": NOW - 1000,
        "received_at_ms": NOW - 500,
    }
    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE, instrument_identity_key=identity,
        bid_depth_quote=0, ask_depth_quote=0, liquidity_evidence=evidence,
    )

    assert out["bid_depth_quote"] == 0
    assert out["ask_depth_quote"] == 0
    assert out["depth_imbalance"] is None
    assert out["depth_component_status"] == "partial"
    assert out["liquidity_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_zero_depth_on_one_side_is_a_valid_boundary_imbalance():
    rows = make_bars(22)
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    evidence = {
        "source": "historical-orderbook-fixture",
        "instrument_identity_key": identity,
        "timestamp_ms": NOW - 1000,
        "received_at_ms": NOW - 500,
    }
    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE, instrument_identity_key=identity,
        bid_depth_quote=0, ask_depth_quote=1000, liquidity_evidence=evidence,
    )

    assert out["depth_imbalance"] == -1.0
    assert out["depth_component_status"] == "available"
    assert out["liquidity_component_status"] == "available"
    assert out["status"] == "available"


def test_volume_quality_spread_only_observation_does_not_claim_depth_coverage():
    rows = make_bars(22)
    identity = "binance|BTCUSDT|spot|BTC|USDT||"
    evidence = {
        "source": "historical-spread-fixture",
        "instrument_identity_key": identity,
        "timestamp_ms": NOW - 1000,
        "received_at_ms": NOW - 500,
    }
    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE, instrument_identity_key=identity,
        spread_bps=2.5, liquidity_evidence=evidence,
    )

    assert out["spread_component_status"] == "available"
    assert out["depth_component_status"] == "not_supplied"
    assert out["depth_imbalance"] is None
    assert out["liquidity_component_status"] == "available"
    assert out["status"] == "available"


@pytest.mark.parametrize(
    ("base_volume", "quote_volume"),
    [(0.0, 25.0), (10.0, 0.0)],
)
def test_volume_quality_rejects_quote_volume_with_inconsistent_zero_base_pair(
    base_volume, quote_volume,
):
    rows = make_bars(22)
    rows[-1]["volume"] = base_volume
    rows[-1]["quote_volume"] = quote_volume

    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["invalid_quote_volume_count"] == 1
    assert out["invalid_quote_volume_reasons"] == [
        {"bar_index": 21, "reason": "quote_base_zero_mismatch"}
    ]
    assert out["latest_quote_volume"] is None
    assert out["quote_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_accepts_zero_base_and_zero_quote_volume_together():
    rows = make_bars(22)
    rows[-1]["volume"] = 0.0
    rows[-1]["quote_volume"] = 0.0
    rows[-1]["trade_count"] = 0
    rows[-1]["taker_buy_base_volume"] = 0.0

    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["invalid_quote_volume_count"] == 0
    assert out["latest_base_volume"] == 0.0
    assert out["latest_quote_volume"] == 0.0
    assert out["relative_volume"] == 0.0
    assert out["relative_quote_volume"] == 0.0
    assert out["quote_component_status"] == "available"
    assert out["taker_flow_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_reports_trade_count_and_taker_buy_flow_metrics():
    rows = make_bars(22)
    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["trade_count_component_status"] == "available"
    assert out["latest_trade_count"] == rows[-1]["trade_count"]
    assert out["relative_trade_count"] is not None
    assert math.isfinite(out["relative_trade_count"])
    assert out["trade_count_change"] is not None
    assert out["taker_flow_component_status"] == "available"
    assert math.isclose(out["taker_buy_ratio"], 0.55, rel_tol=0, abs_tol=1e-12)
    assert math.isclose(out["taker_buy_imbalance"], 0.10, rel_tol=0, abs_tol=1e-12)
    assert math.isclose(
        out["latest_taker_sell_base_volume"],
        rows[-1]["volume"] * 0.45,
        rel_tol=0, abs_tol=1e-12,
    )
    assert out["status"] == "available"


def test_volume_quality_partial_trade_count_baseline_is_not_hidden():
    rows = make_bars(22)
    rows[4].pop("trade_count")

    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["trade_count_baseline_sample_count"] == 19
    assert out["trade_count_baseline_complete"] is False
    assert out["trade_count_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_invalid_trade_count_is_explicit_and_partial():
    rows = make_bars(22)
    rows[-1]["trade_count"] = -1

    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["invalid_trade_count_count"] == 1
    assert out["invalid_trade_count_reasons"] == [
        {"bar_index": 21, "reason": "trade_count_must_be_nonnegative_integer"}
    ]
    assert out["latest_trade_count"] is None
    assert out["trade_count_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_taker_buy_outside_base_volume_is_invalid_and_partial():
    rows = make_bars(22)
    rows[-1]["taker_buy_base_volume"] = rows[-1]["volume"] + 0.01

    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["invalid_taker_buy_count"] == 1
    assert out["invalid_taker_buy_reasons"] == [
        {"bar_index": 21, "reason": "taker_buy_base_volume_out_of_range"}
    ]
    assert out["latest_taker_buy_base_volume"] is None
    assert out["taker_buy_ratio"] is None
    assert out["taker_flow_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_zero_volume_and_zero_taker_buy_has_no_flow_ratio():
    rows = make_bars(22)
    rows[-1]["volume"] = 0.0
    rows[-1]["quote_volume"] = 0.0
    rows[-1]["trade_count"] = 0
    rows[-1]["taker_buy_base_volume"] = 0.0

    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["latest_taker_buy_base_volume"] == 0.0
    assert out["latest_taker_sell_base_volume"] == 0.0
    assert out["taker_buy_ratio"] is None
    assert out["taker_buy_imbalance"] is None
    assert out["taker_flow_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_does_not_require_optional_trade_count_or_taker_fields():
    rows = [{"close": 100 + i, "volume": 10 + i} for i in range(4)]
    out = analyze_volume_quality(rows, baseline_window=2)

    assert out["trade_count_component_status"] == "not_supplied"
    assert out["taker_flow_component_status"] == "not_supplied"


def test_volume_quality_rejects_trade_count_outside_exact_numeric_range():
    rows = make_bars(22)
    rows[-1]["trade_count"] = str(2**53)

    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["invalid_trade_count_count"] == 1
    assert out["invalid_trade_count_reasons"] == [
        {"bar_index": 21, "reason": "trade_count_exceeds_exact_float_integer_range"}
    ]
    assert out["latest_trade_count"] is None
    assert out["trade_count_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_rejects_trade_count_with_inconsistent_zero_volume_state():
    rows = make_bars(22)
    rows[-1]["volume"] = 0.0
    rows[-1]["quote_volume"] = 0.0
    rows[-1]["trade_count"] = 1
    rows[-1]["taker_buy_base_volume"] = 0.0

    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["invalid_trade_count_count"] == 1
    assert out["invalid_trade_count_reasons"] == [
        {"bar_index": 21, "reason": "trade_count_volume_zero_mismatch"}
    ]
    assert out["latest_trade_count"] is None
    assert out["trade_count_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_trade_count_change_with_zero_previous_count_is_partial():
    rows = make_bars(22)
    rows[-2]["volume"] = 0.0
    rows[-2]["quote_volume"] = 0.0
    rows[-2]["trade_count"] = 0
    rows[-2]["taker_buy_base_volume"] = 0.0

    out = analyze_volume_quality(
        rows, baseline_window=20, observed_at_ms=NOW,
        expected_interval_ms=MINUTE,
    )

    assert out["trade_count_baseline_complete"] is True
    assert out["relative_trade_count"] is not None
    assert out["trade_count_change"] is None
    assert out["trade_count_component_status"] == "partial"
    assert out["status"] == "partial"


def test_volume_quality_propagates_normalizer_rejections_for_optional_components():
    rows = make_bars(5)
    for row in rows:
        row["quote_volume"] = -1.0
        row["trade_count"] = -1
        row["taker_buy_base_volume"] = row["volume"] + 1.0

    normalized_rows = normalize_ohlcv(
        rows, observed_at_ms=NOW, expected_interval_ms=MINUTE,
    )
    assert normalized_rows["status"] == "partial"
    assert normalized_rows["quality"]["rejected"]["invalid_quote_volume"] == 5
    assert normalized_rows["quality"]["rejected"]["invalid_trade_count"] == 5
    assert normalized_rows["quality"]["rejected"]["invalid_taker_buy_volume"] == 5

    out = analyze_volume_quality(normalized_rows, baseline_window=3)

    assert out["quote_component_status"] == "partial"
    assert out["trade_count_component_status"] == "partial"
    assert out["taker_flow_component_status"] == "partial"
    assert out["invalid_quote_volume_count"] == 5
    assert out["invalid_trade_count_count"] == 5
    assert out["invalid_taker_buy_count"] == 5
    upstream_rejections = out["upstream_optional_rejections"]
    assert upstream_rejections["invalid_quote_volume"] == 5
    assert upstream_rejections["invalid_trade_count"] == 5
    assert upstream_rejections["invalid_taker_buy_volume"] == 5
    assert upstream_rejections["invalid_taker_sell_volume"] == 0
    assert upstream_rejections["invalid_side_volume"] == 0
    assert upstream_rejections["invalid_side_trade_count"] == 0
    assert out["status"] == "partial"



def _lesson5_swing_bars(highs, lows):
    assert len(highs) == len(lows)
    rows = []
    for index, (high, low) in enumerate(zip(highs, lows)):
        midpoint = (high + low) / 2
        rows.append({
            "open_time_ms": index * MINUTE + 1,
            "close_time_ms": (index + 1) * MINUTE + 1,
            "open": midpoint,
            "high": high,
            "low": low,
            "close": midpoint,
            "volume": 1,
        })
    return rows


def test_lesson5_equal_high_candidates_are_not_published_as_unique_swings():
    bars = _lesson5_swing_bars(
        [6, 8, 8, 7, 6],
        [3, 2, 2, 3, 4],
    )
    out = detect_swings(
        bars, left_bars=1, right_bars=1,
        expected_interval_ms=MINUTE, observed_at_ms=NOW,
    )
    # The two equal highs invalidate both high candidates; a tied level is
    # not arbitrarily selected as a confirmed swing.
    assert not [s for s in out["swings"] if s["type"] == "swing_high"]
    assert out["score"] is None
    assert out["lookahead_safe"] is True


def test_lesson5_rejects_confirmation_bar_not_yet_closed_at_observation_time():
    bars = _lesson5_swing_bars([2, 5, 3, 4, 2], [4, 3, 4, 2, 3])
    confirmation_close = bars[2]["close_time_ms"]
    out = detect_swings(
        bars, left_bars=1, right_bars=1,
        expected_interval_ms=MINUTE,
        observed_at_ms=confirmation_close - 1,
    )
    assert out["status"] == "invalid_data"
    assert out["lookahead_safe"] is False
    assert out["swings"] == []


def test_lesson5_classifies_higher_highs_and_higher_lows_as_uptrend_structure():
    bars = _lesson5_swing_bars(
        [8, 10, 9, 9, 11, 10, 12, 13, 11],
        [5, 4, 6, 3, 5, 4, 6, 5, 6],
    )
    out = detect_swings(
        bars, left_bars=1, right_bars=1,
        expected_interval_ms=MINUTE, observed_at_ms=NOW,
    )
    assert out["structure"] == "uptrend_structure"
    assert out["swing_high_count"] >= 2
    assert out["swing_low_count"] >= 2
    assert out["score"] is None


def test_lesson5_classifies_lower_highs_and_lower_lows_as_downtrend_structure():
    bars = _lesson5_swing_bars(
        [12, 10, 13, 11, 12, 10, 11, 9, 10],
        [8, 9, 7, 8, 6, 7, 5, 6, 7],
    )
    out = detect_swings(
        bars, left_bars=1, right_bars=1,
        expected_interval_ms=MINUTE, observed_at_ms=NOW,
    )
    assert out["structure"] == "downtrend_structure"
    assert out["swing_high_count"] >= 2
    assert out["swing_low_count"] >= 2
    assert out["score"] is None


def test_lesson2_reports_bullish_bearish_and_doji_geometry_exactly():
    rows = [
        {"open_time_ms": NOW-3*MINUTE, "close_time_ms": NOW-2*MINUTE,
         "open": 100.0, "high": 110.0, "low": 90.0, "close": 105.0, "volume": 10.0},
        {"open_time_ms": NOW-2*MINUTE, "close_time_ms": NOW-MINUTE,
         "open": 100.0, "high": 108.0, "low": 88.0, "close": 90.0, "volume": 8.0},
        {"open_time_ms": NOW-MINUTE, "close_time_ms": NOW,
         "open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0, "volume": 0.0},
    ]
    source = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    out = analyze_candles(source)

    assert out["status"] == "available"
    bullish, bearish, doji = out["candles"]
    assert bullish["direction"] == "bullish"
    assert bullish["body_pct_of_open"] == pytest.approx(5.0)
    assert bullish["range_pct_of_open"] == pytest.approx(20.0)
    assert bullish["body_to_range"] == pytest.approx(0.25)
    assert bullish["upper_wick_pct_of_open"] == pytest.approx(5.0)
    assert bullish["lower_wick_pct_of_open"] == pytest.approx(10.0)
    assert bullish["close_location"] == pytest.approx(0.75)
    assert bearish["direction"] == "bearish"
    assert bearish["body_to_range"] == pytest.approx(0.5)
    assert bearish["close_location"] == pytest.approx(0.1)
    assert doji["direction"] == "doji"
    assert doji["volume"] == 0.0


def test_lesson2_zero_range_doji_uses_null_for_undefined_ratios():
    rows = [{
        "open_time_ms": NOW-MINUTE, "close_time_ms": NOW,
        "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0,
        "volume": 0.0,
    }]
    source = normalize_ohlcv(rows, observed_at_ms=NOW, expected_interval_ms=MINUTE)
    out = analyze_candles(source)

    assert out["status"] == "available"
    candle = out["candles"][0]
    assert candle["direction"] == "doji"
    assert candle["range_pct_of_open"] == 0.0
    assert candle["body_pct_of_open"] == 0.0
    assert candle["body_to_range"] is None
    assert candle["close_location"] is None
    assert candle["upper_wick_pct_of_open"] == 0.0
    assert candle["lower_wick_pct_of_open"] == 0.0
