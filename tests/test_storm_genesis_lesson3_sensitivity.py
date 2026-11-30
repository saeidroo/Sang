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
