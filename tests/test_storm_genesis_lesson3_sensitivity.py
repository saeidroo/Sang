"""Lesson 3 sensitivity regressions using deterministic historical observations."""
from datetime import datetime, timezone

import pytest

from backend.learning.storm_genesis_foundation import analyze_return_risk

DAY_MS = 86_400_000
CLOSES = [100.0, 102.0, 99.0, 103.0, 98.0]
TIMESTAMPS = [
    int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp() * 1000) + i * DAY_MS
    for i in range(len(CLOSES))
]
OBSERVED_AT = TIMESTAMPS[-1]


def run_risk(min_returns, closes=CLOSES, timestamps=TIMESTAMPS, confidence=0.95):
    return analyze_return_risk(
        closes,
        timestamps_ms=timestamps,
        expected_interval_ms=DAY_MS,
        observed_at_ms=OBSERVED_AT,
        min_returns=min_returns,
        confidence=confidence,
    )


@pytest.mark.parametrize(
    ("minimum", "expected_status"),
    [(2, "available"), (3, "available"), (5, "insufficient_data")],
)
def test_lesson_3_sample_size_threshold_is_explicit(minimum, expected_status):
    result = run_risk(minimum)
    assert result["status"] == expected_status
    assert result["sample_size"] == 4
    assert result["timestamp_semantics"] == "price_observation_time_ms"
    assert result["score"] is None
    assert result.get("trade_instruction") is None


def test_lesson_3_higher_minimum_sample_requirement_never_adds_evidence():
    smaller_requirement = run_risk(2)
    larger_requirement = run_risk(5)
    assert smaller_requirement["status"] == "available"
    assert larger_requirement["status"] == "insufficient_data"
    # Metrics remain descriptive outputs, but insufficient sample size blocks availability.
    assert larger_requirement["historical_var_loss"] is not None
    assert larger_requirement["historical_cvar_loss"] is not None


def test_lesson_3_confidence_sensitivity_uses_same_historical_sample():
    lower_tail_confidence = run_risk(2, confidence=0.90)
    higher_tail_confidence = run_risk(2, confidence=0.95)
    assert lower_tail_confidence["status"] == "available"
    assert higher_tail_confidence["status"] == "available"
    assert lower_tail_confidence["sample_size"] == higher_tail_confidence["sample_size"] == 4
    assert lower_tail_confidence["confidence"] == 0.90
    assert higher_tail_confidence["confidence"] == 0.95
    assert lower_tail_confidence["score"] is None
    assert higher_tail_confidence["score"] is None
    assert lower_tail_confidence["trade_instruction"] is None
    assert higher_tail_confidence["trade_instruction"] is None


def test_lesson_3_rejects_future_observation_cutoff_without_partial_promotion():
    future_timestamps = list(TIMESTAMPS)
    future_timestamps[-1] = OBSERVED_AT + DAY_MS
    result = run_risk(2, timestamps=future_timestamps)
    assert result["status"] == "invalid_data"
    assert result["reason"] == "timestamp_after_observation"
    assert result["score"] is None
    assert result.get("trade_instruction") is None



def test_lesson_3_risk_metrics_match_independent_hand_calculation():
    # Returns are exactly the intended sequence to practical float precision:
    # -10%, +5%, -20%, +10%. Loss quantiles are interpolated at confidence 75%.
    closes = [100.0, 90.0, 94.5, 75.6, 83.16]
    timestamps = [
        int(datetime(2024, 2, 1, tzinfo=timezone.utc).timestamp() * 1000) + i * DAY_MS
        for i in range(len(closes))
    ]
    result = analyze_return_risk(
        closes, timestamps_ms=timestamps, expected_interval_ms=DAY_MS,
        observed_at_ms=timestamps[-1], confidence=0.75, min_returns=4,
    )
    assert result["status"] == "available"
    assert result["sample_size"] == 4
    assert result["mean_return"] == pytest.approx(-0.0375, abs=1e-12)
    assert result["cumulative_return"] == pytest.approx(-0.1684, abs=1e-12)
    assert result["max_drawdown"] == pytest.approx(0.244, abs=1e-12)
    assert result["downside_deviation"] == pytest.approx((0.0125) ** 0.5, abs=1e-12)
    assert result["historical_var_loss"] == pytest.approx(0.125, abs=1e-12)
    assert result["historical_cvar_loss"] == pytest.approx(0.2, abs=1e-12)
    assert result["score"] is None
    assert result["trade_instruction"] is None


def test_lesson_3_flat_price_series_has_zero_descriptive_risk():
    closes = [100.0] * 5
    timestamps = [
        int(datetime(2024, 3, 1, tzinfo=timezone.utc).timestamp() * 1000) + i * DAY_MS
        for i in range(len(closes))
    ]
    result = analyze_return_risk(
        closes, timestamps_ms=timestamps, expected_interval_ms=DAY_MS,
        observed_at_ms=timestamps[-1], confidence=0.75, min_returns=4,
    )
    assert result["status"] == "available"
    assert result["mean_return"] == pytest.approx(0.0)
    assert result["volatility_sample"] == pytest.approx(0.0)
    assert result["downside_deviation"] == pytest.approx(0.0)
    assert result["max_drawdown"] == pytest.approx(0.0)
    assert result["historical_var_loss"] == pytest.approx(0.0)
    assert result["historical_cvar_loss"] == pytest.approx(0.0)
    assert result["score"] is None
    assert result["trade_instruction"] is None



@pytest.mark.parametrize(
    ("closes", "reason"),
    [
        ([1e-308, 1e308], "return_ratio_overflow"),
        ([1e308, 1e-308], "return_ratio_underflow"),
    ],
)
def test_lesson_3_rejects_extreme_price_ratios_without_non_finite_returns(closes, reason):
    timestamps = [
        int(datetime(2024, 4, 1, tzinfo=timezone.utc).timestamp() * 1000),
        int(datetime(2024, 4, 2, tzinfo=timezone.utc).timestamp() * 1000),
    ]
    result = analyze_return_risk(
        closes,
        timestamps_ms=timestamps,
        expected_interval_ms=DAY_MS,
        observed_at_ms=timestamps[-1],
        min_returns=2,
    )
    assert result["status"] == "invalid_data"
    assert result["reason"] == reason
    assert result["score"] is None


def test_lesson_3_rejects_boolean_timestamps_as_invalid_data():
    timestamps = list(TIMESTAMPS)
    timestamps[0] = True
    result = run_risk(2, timestamps=timestamps)
    assert result["status"] == "invalid_data"
    assert result["reason"] == "timestamps_must_be_positive_integers"
    assert result["score"] is None


def test_lesson_3_one_close_has_no_return_observation():
    timestamp = TIMESTAMPS[-1]
    result = analyze_return_risk(
        [100.0],
        timestamps_ms=[timestamp],
        expected_interval_ms=DAY_MS,
        observed_at_ms=timestamp,
        min_returns=2,
    )
    assert result["status"] == "insufficient_data"
    assert result["sample_size"] == 0
    assert result["timestamp_semantics"] == "price_observation_time_ms"
    assert result["timestamp_order_verified"] is True
    assert result["timestamp_spacing_verified"] is False
    assert result["point_in_time_verified"] is True
    assert result["score"] is None



def test_lesson_3_fractional_cvar_tail_weights_partial_next_observation():
    closes = [100.0, 90.0, 94.5, 75.6, 83.16]
    timestamps = [
        int(datetime(2024, 5, 1, tzinfo=timezone.utc).timestamp() * 1000) + i * DAY_MS
        for i in range(len(closes))
    ]
    result = analyze_return_risk(
        closes,
        timestamps_ms=timestamps,
        expected_interval_ms=DAY_MS,
        observed_at_ms=timestamps[-1],
        confidence=0.70,
        min_returns=4,
    )
    assert result["status"] == "available"
    assert result["cvar_tail_mass"] == pytest.approx(1.2)
    assert result["historical_var_loss"] == pytest.approx(0.11)
    assert result["historical_cvar_loss"] == pytest.approx((0.20 + 0.20 * 0.10) / 1.2)
    assert result["score"] is None
    assert result["trade_instruction"] is None


@pytest.mark.parametrize(
    ("confidence", "minimum"),
    [
        (0.50, 2),
        (1.00, 2),
        (True, 2),
        (float("nan"), 2),
        (0.95, True),
        (0.95, 1),
    ],
)
def test_lesson_3_rejects_invalid_confidence_and_sample_requirements(confidence, minimum):
    result = analyze_return_risk(
        CLOSES,
        timestamps_ms=TIMESTAMPS,
        expected_interval_ms=DAY_MS,
        observed_at_ms=OBSERVED_AT,
        confidence=confidence,
        min_returns=minimum,
    )
    assert result["status"] == "invalid_request"
    assert result["reason"] == "invalid_confidence_or_minimum"
    assert result["score"] is None


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        ("duplicate", "timestamps_must_be_strictly_increasing"),
        ("reverse", "timestamps_must_be_strictly_increasing"),
        ("gap", "timestamps_must_match_expected_interval"),
    ],
)
def test_lesson_3_rejects_duplicate_reversed_or_gapped_observation_times(mutate, reason):
    timestamps = list(TIMESTAMPS)
    if mutate == "duplicate":
        timestamps[2] = timestamps[1]
    elif mutate == "reverse":
        timestamps[2] = timestamps[1] - DAY_MS
    elif mutate == "gap":
        timestamps[0] = timestamps[0] - DAY_MS
    result = run_risk(2, timestamps=timestamps)
    assert result["status"] == "invalid_data"
    assert result["reason"] == reason
    assert result["score"] is None


def test_lesson_3_empty_close_series_does_not_claim_timestamp_verification():
    result = analyze_return_risk(
        [],
        timestamps_ms=[],
        expected_interval_ms=DAY_MS,
        observed_at_ms=OBSERVED_AT,
        min_returns=2,
    )
    assert result["status"] == "insufficient_data"
    assert result["sample_size"] == 0
    assert result["timestamp_order_verified"] is False
    assert result["timestamp_spacing_verified"] is False
    assert result["point_in_time_verified"] is False
    assert result["score"] is None


def test_lesson_3_rejects_boolean_close_values():
    result = analyze_return_risk(
        [100.0, True],
        timestamps_ms=TIMESTAMPS[:2],
        expected_interval_ms=DAY_MS,
        observed_at_ms=TIMESTAMPS[1],
        min_returns=2,
    )
    assert result["status"] == "invalid_data"
    assert result["reason"] == "close_must_be_positive_finite"
    assert result["score"] is None



def test_lesson_3_flags_long_compounding_that_rounds_to_total_loss():
    base = int(datetime(2024, 5, 1, tzinfo=timezone.utc).timestamp() * 1000)
    count = 4001
    closes = [0.99 ** index for index in range(count)]
    timestamps = [base + index * 60_000 for index in range(count)]

    result = analyze_return_risk(
        closes,
        timestamps_ms=timestamps,
        expected_interval_ms=60_000,
        observed_at_ms=timestamps[-1],
        min_returns=100,
    )

    # Every observed close remains strictly positive, so a displayed -100%
    # total return / drawdown is a floating-point precision boundary.
    assert closes[-1] > 0.0
    assert result["cumulative_return"] == -1.0
    assert result["max_drawdown"] == 1.0
    assert result["status"] == "partial"
    assert "cumulative_return_rounds_to_total_loss" in result["numeric_warnings"]
    assert "max_drawdown_rounds_to_full_loss" in result["numeric_warnings"]
    assert result["score"] is None
    assert result["trade_instruction"] is None
