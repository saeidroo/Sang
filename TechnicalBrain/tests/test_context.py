import math

import pytest

from technical_brain.contracts import AnalysisRequest, Candle, EngineStatus
from technical_brain.engines.context import build_feature_context


def make_request(closes, volumes=None):
    volumes = volumes or [100.0] * len(closes)
    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=close * 0.99,
            high=close * 1.02,
            low=close * 0.98,
            close=close,
            volume=volumes[i],
        )
        for i, close in enumerate(closes)
    )
    return AnalysisRequest("TEST", "1m", candles[-1].close_time_ms, candles)


def test_returns_are_aligned_and_first_candle_has_no_return():
    result = build_feature_context(
        make_request([100, 110, 99]), return_volatility_period=2,
        relative_volume_period=2, atr_period=2,
    )
    assert result.simple_return[0] is None
    assert result.simple_return[1] == pytest.approx(0.1)
    assert result.simple_return[2] == pytest.approx(-0.1)
    assert result.log_return[1] == pytest.approx(math.log(1.1))
    assert len(result.timestamps_ms) == 3


def test_rolling_volatility_requires_full_window_of_returns():
    result = build_feature_context(
        make_request([100, 101, 102, 103]), return_volatility_period=2,
        relative_volume_period=1, atr_period=2,
    )
    assert result.rolling_return_volatility[:2] == (None, None)
    assert result.rolling_return_volatility[2] is not None
    assert result.rolling_return_volatility[3] is not None


def test_relative_volume_uses_only_prior_candles():
    result = build_feature_context(
        make_request([100, 101, 102], [10, 20, 90]),
        return_volatility_period=2, relative_volume_period=2, atr_period=2,
    )
    assert result.relative_volume[:2] == (None, None)
    assert result.relative_volume[2] == pytest.approx(6.0)


def test_future_volume_change_does_not_rewrite_past_relative_volume():
    prefix = build_feature_context(
        make_request([100, 101, 102], [10, 20, 90]),
        return_volatility_period=2, relative_volume_period=2, atr_period=2,
    )
    full = build_feature_context(
        make_request([100, 101, 102, 103], [10, 20, 90, 500]),
        return_volatility_period=2, relative_volume_period=2, atr_period=2,
    )
    assert full.relative_volume[:3] == prefix.relative_volume


def test_future_close_does_not_rewrite_past_returns_or_volatility():
    prefix = build_feature_context(
        make_request([100, 101, 102]), return_volatility_period=2,
        relative_volume_period=1, atr_period=2,
    )
    full = build_feature_context(
        make_request([100, 101, 102, 80]), return_volatility_period=2,
        relative_volume_period=1, atr_period=2,
    )
    assert full.simple_return[:3] == prefix.simple_return
    assert full.log_return[:3] == prefix.log_return
    assert full.rolling_return_volatility[:3] == prefix.rolling_return_volatility


def test_relative_volume_zero_baseline_abstains_for_that_index_with_warning():
    result = build_feature_context(
        make_request([100, 101, 102], [0, 0, 10]),
        return_volatility_period=2, relative_volume_period=2, atr_period=2,
    )
    assert result.relative_volume[2] is None
    assert "CANDLE_2_RELATIVE_VOLUME_BASELINE_ZERO" in result.warnings


def test_price_scaling_preserves_returns_volatility_and_atr_fraction():
    base = build_feature_context(
        make_request([100, 105, 103, 110]), return_volatility_period=2,
        relative_volume_period=2, atr_period=2,
    )
    scaled_request = make_request([v * 1000 for v in [100, 105, 103, 110]])
    scaled = build_feature_context(
        scaled_request, return_volatility_period=2,
        relative_volume_period=2, atr_period=2,
    )
    assert scaled.simple_return == pytest.approx(base.simple_return, nan_ok=True)
    assert scaled.log_return == pytest.approx(base.log_return, nan_ok=True)
    assert scaled.rolling_return_volatility == pytest.approx(
        base.rolling_return_volatility, nan_ok=True
    )
    assert scaled.atr_fraction == pytest.approx(base.atr_fraction, nan_ok=True)


def test_insufficient_history_is_explicitly_abstained():
    result = build_feature_context(
        make_request([100]), return_volatility_period=2,
        relative_volume_period=2, atr_period=3,
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "FEATURE_WARMUP_INCOMPLETE"


@pytest.mark.parametrize("name,kwargs", [
    ("RETURN_VOLATILITY_PERIOD", {"return_volatility_period": 1}),
    ("RELATIVE_VOLUME_PERIOD", {"relative_volume_period": 0}),
    ("ATR_PERIOD", {"atr_period": 0}),
])
def test_invalid_feature_period_is_rejected(name, kwargs):
    result = build_feature_context(make_request([100, 101, 102]), **kwargs)
    assert result.status == EngineStatus.ERROR
    assert result.errors == (f"{name}_OUT_OF_RANGE",)


def test_boolean_period_is_rejected():
    result = build_feature_context(
        make_request([100, 101, 102]), return_volatility_period=True
    )
    assert result.status == EngineStatus.ERROR
    assert result.errors == ("RETURN_VOLATILITY_PERIOD_MUST_BE_INTEGER",)


def test_context_propagates_input_gap_warnings():
    request = make_request([100, 101, 102])
    candles = (
        request.candles[0],
        Candle(120000, 179999, 101, 104, 100, 102, 100),
        Candle(180000, 239999, 102, 105, 101, 103, 100),
    )
    request = AnalysisRequest("TEST", "1m", 239999, candles)
    result = build_feature_context(
        request, return_volatility_period=2, relative_volume_period=2, atr_period=2
    )
    assert "CANDLE_1_GAP_DETECTED:1" in result.warnings


def test_output_arrays_match_input_length():
    request = make_request([100, 101, 99, 103, 102])
    result = build_feature_context(
        request, return_volatility_period=2, relative_volume_period=2, atr_period=2
    )
    for values in (
        result.simple_return, result.log_return, result.rolling_return_volatility,
        result.relative_volume, result.atr_fraction,
    ):
        assert len(values) == len(request.candles)
