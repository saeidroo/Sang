import pytest

from technical_brain.contracts import AnalysisRequest, Candle, EngineStatus
from technical_brain.engines.normalization import analyze_normalization


def make_request(rows, *, as_of=None, scale=1.0, shift=0.0):
    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=o * scale + shift,
            high=h * scale + shift,
            low=l * scale + shift,
            close=c * scale + shift,
            volume=100.0,
        )
        for i, (o, h, l, c) in enumerate(rows)
    )
    return AnalysisRequest(
        symbol="TEST",
        timeframe="1m",
        as_of_ms=as_of if as_of is not None else candles[-1].close_time_ms,
        candles=candles,
    )


ROWS = [
    (10, 12, 9, 11),
    (11, 14, 10, 13),
    (13, 15, 12, 12),
    (12, 13, 8, 9),
    (9, 11, 7, 10),
]


def test_true_range_uses_previous_close_for_gaps():
    result = analyze_normalization(make_request(ROWS), atr_period=3)
    assert result.true_range == (3.0, 4.0, 3.0, 5.0, 4.0)


def test_wilder_atr_seed_and_recursive_values_are_exact():
    result = analyze_normalization(make_request(ROWS), atr_period=3)
    assert result.status == EngineStatus.VALID
    assert result.atr[:2] == (None, None)
    assert result.atr[2] == pytest.approx(10 / 3)
    assert result.atr[3] == pytest.approx((10 / 3 * 2 + 5) / 3)
    assert result.atr[4] == pytest.approx((result.atr[3] * 2 + 4) / 3)


def test_warmup_is_explicit_abstention_not_zero_atr():
    result = analyze_normalization(make_request(ROWS[:2]), atr_period=3)
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "ATR_WARMUP_INCOMPLETE"
    assert result.atr == (None, None)
    assert result.true_range == (3.0, 4.0)


def test_timestamps_are_aligned_one_to_one_with_input_candles():
    request = make_request(ROWS)
    result = analyze_normalization(request, atr_period=3)
    assert result.timestamps_ms == tuple(c.close_time_ms for c in request.candles)
    assert len(result.true_range) == len(request.candles)
    assert len(result.atr) == len(request.candles)


def test_positive_price_scaling_scales_tr_and_atr_but_preserves_atr_fraction():
    base = analyze_normalization(make_request(ROWS), atr_period=3)
    scaled = analyze_normalization(
        make_request(ROWS, scale=25.0), atr_period=3
    )
    assert scaled.true_range == pytest.approx([v * 25 for v in base.true_range])
    assert scaled.atr[2:] == pytest.approx([v * 25 for v in base.atr[2:]])
    assert scaled.atr_fraction[2:] == pytest.approx(base.atr_fraction[2:])


def test_price_translation_does_not_change_true_range_or_atr():
    base = analyze_normalization(make_request(ROWS), atr_period=3)
    shifted = analyze_normalization(
        make_request(ROWS, shift=1000.0), atr_period=3
    )
    assert shifted.true_range == pytest.approx(base.true_range)
    assert shifted.atr[2:] == pytest.approx(base.atr[2:])


def test_appending_future_candles_does_not_rewrite_past_atr_values():
    prefix = analyze_normalization(make_request(ROWS[:4]), atr_period=3)
    full = analyze_normalization(make_request(ROWS), atr_period=3)
    assert full.true_range[:4] == prefix.true_range
    assert full.atr[:4] == prefix.atr


def test_open_or_future_candle_is_rejected():
    request = make_request(ROWS, as_of=100_000)
    result = analyze_normalization(request, atr_period=3)
    assert result.status == EngineStatus.ERROR
    assert any("FUTURE_OR_OPEN_CANDLE" in item for item in result.errors)


@pytest.mark.parametrize("period", [0, -1, 10001])
def test_invalid_atr_period_is_rejected(period):
    result = analyze_normalization(make_request(ROWS), atr_period=period)
    assert result.status == EngineStatus.ERROR
    assert result.errors == ("ATR_PERIOD_OUT_OF_RANGE",)


def test_boolean_atr_period_is_rejected():
    result = analyze_normalization(make_request(ROWS), atr_period=True)
    assert result.status == EngineStatus.ERROR
    assert result.errors == ("ATR_PERIOD_MUST_BE_INTEGER",)


def test_non_positive_prices_are_rejected_before_division():
    bad_rows = [(0, 2, 0, 1), (1, 2, 1, 2)]
    result = analyze_normalization(make_request(bad_rows), atr_period=1)
    assert result.status == EngineStatus.ERROR
    assert result.errors == ("CANDLE_0_NON_POSITIVE_PRICE",)


def test_timeframe_gap_warning_is_preserved_in_normalization_result():
    candles = (
        Candle(0, 59999, 10, 12, 9, 11, 100),
        Candle(120000, 179999, 11, 13, 10, 12, 120),
        Candle(180000, 239999, 12, 14, 11, 13, 110),
    )
    request = AnalysisRequest("TEST", "1m", 240000, candles)
    result = analyze_normalization(request, atr_period=2)
    assert "CANDLE_1_GAP_DETECTED:1" in result.warnings
