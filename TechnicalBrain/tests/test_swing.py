from technical_brain.contracts import AnalysisRequest, Candle, EngineStatus
from technical_brain.engines.swing import SwingEngine


def make_request(highs, lows, *, as_of=None, scale=1.0, shift=0.0):
    candles = []
    for index, (high, low) in enumerate(zip(highs, lows)):
        high = high * scale + shift
        low = low * scale + shift
        close = (high + low) / 2
        candles.append(
            Candle(
                open_time_ms=index * 60_000,
                close_time_ms=(index + 1) * 60_000 - 1,
                open=close,
                high=high,
                low=low,
                close=close,
                volume=100.0,
            )
        )
    return AnalysisRequest(
        symbol="TEST",
        timeframe="1m",
        as_of_ms=as_of if as_of is not None else candles[-1].close_time_ms,
        candles=tuple(candles),
    )


def test_pivot_is_reported_only_after_right_side_confirmation():
    highs = [3, 4, 8, 5, 4, 5, 6]
    lows = [1, 2, 3, 2, 1, 2, 3]
    request = make_request(highs, lows)
    result = SwingEngine(left_bars=2, right_bars=2).analyze(request)

    high = next(point for point in result.swings if point.kind == "HIGH")
    assert high.index == 2
    assert high.confirmed_at_index == 4
    assert high.confirmed_at_ms == request.candles[4].close_time_ms


def test_low_pivot_is_detected_with_same_causal_confirmation_rule():
    highs = [8, 7, 6, 7, 8, 7, 6]
    lows = [5, 4, 2, 4, 5, 4, 3]
    result = SwingEngine(left_bars=2, right_bars=2).analyze(make_request(highs, lows))

    low = next(point for point in result.swings if point.kind == "LOW")
    assert low.index == 2
    assert low.price == 2
    assert low.confirmed_at_index == 4


def test_pivot_waits_for_the_full_right_window():
    highs = [3, 4, 8, 5]
    lows = [1, 2, 3, 2]
    engine = SwingEngine(left_bars=2, right_bars=2)

    partial = engine.analyze(make_request(highs, lows))
    assert not [point for point in partial.swings if point.index == 2]

    completed = engine.analyze(make_request(highs + [4], lows + [1]))
    assert any(point.kind == "HIGH" and point.index == 2 for point in completed.swings)


def test_equal_high_plateau_is_not_counted_as_unique_swing():
    highs = [3, 4, 8, 8, 4, 3, 2]
    lows = [1, 2, 3, 2, 1, 2, 3]
    result = SwingEngine(left_bars=2, right_bars=2).analyze(make_request(highs, lows))
    assert not [point for point in result.swings if point.kind == "HIGH"]


def test_insufficient_history_abstains_instead_of_returning_empty_valid_signal():
    request = make_request([3, 4, 5], [1, 2, 3])
    result = SwingEngine(left_bars=3, right_bars=3).analyze(request)
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "INSUFFICIENT_RIGHT_AND_LEFT_CONTEXT"


def test_future_or_open_candle_is_rejected():
    request = make_request(
        [3, 4, 8, 5, 4, 5, 6],
        [1, 2, 3, 2, 1, 2, 3],
        as_of=100_000,
    )
    result = SwingEngine(left_bars=2, right_bars=2).analyze(request)
    assert result.status == EngineStatus.ERROR
    assert any("FUTURE_OR_OPEN_CANDLE" in error for error in result.errors)


def test_positive_price_scaling_and_translation_do_not_change_pivot_indices():
    highs = [3, 4, 8, 5, 4, 5, 6]
    lows = [1, 2, 3, 2, 1, 2, 3]
    base = SwingEngine(2, 2).analyze(make_request(highs, lows))
    transformed = SwingEngine(2, 2).analyze(
        make_request(highs, lows, scale=17.5, shift=1234.0)
    )
    base_signature = [(p.index, p.kind) for p in base.swings]
    transformed_signature = [(p.index, p.kind) for p in transformed.swings]
    assert base_signature == transformed_signature


def test_bad_window_parameters_are_rejected():
    try:
        SwingEngine(left_bars=0, right_bars=2)
    except ValueError as exc:
        assert "at_least_1" in str(exc)
    else:
        raise AssertionError("zero left_bars must be rejected")


def test_timeframe_gap_warning_is_preserved_in_swing_result():
    highs = [3, 4, 8, 5, 4, 5, 6]
    lows = [1, 2, 3, 2, 1, 2, 3]
    request = make_request(highs, lows)
    shifted = tuple(
        Candle(
            open_time_ms=c.open_time_ms + (60_000 if i >= 4 else 0),
            close_time_ms=c.close_time_ms + (60_000 if i >= 4 else 0),
            open=c.open, high=c.high, low=c.low, close=c.close, volume=c.volume,
        )
        for i, c in enumerate(request.candles)
    )
    request = AnalysisRequest("TEST", "1m", shifted[-1].close_time_ms, shifted)
    result = SwingEngine(2, 2).analyze(request)
    assert any("GAP_DETECTED" in warning for warning in result.warnings)


def test_outside_bar_can_be_both_confirmed_high_and_low():
    highs = [6, 5, 8, 5, 6, 5, 6]
    lows = [5, 4, 1, 4, 5, 4, 3]
    result = SwingEngine(2, 2).analyze(make_request(highs, lows))
    at_pivot = [point.kind for point in result.swings if point.index == 2]
    assert at_pivot == ["HIGH", "LOW"]


def test_asymmetric_confirmation_window_uses_exact_right_edge():
    highs = [3, 8, 5, 4, 3, 5]
    lows = [1, 2, 3, 2, 1, 2]
    result = SwingEngine(left_bars=1, right_bars=3).analyze(
        make_request(highs, lows)
    )
    high = next(point for point in result.swings if point.kind == "HIGH")
    assert high.index == 1
    assert high.confirmed_at_index == 4


def test_appending_future_candles_does_not_rewrite_confirmed_swings():
    highs = [3, 4, 8, 5, 4, 5, 6]
    lows = [1, 2, 3, 2, 1, 2, 3]
    prefix = SwingEngine(2, 2).analyze(
        make_request(highs[:5], lows[:5])
    )
    full = SwingEngine(2, 2).analyze(make_request(highs, lows))
    prefix_points = [
        (p.index, p.price, p.kind, p.confirmed_at_index, p.confirmed_at_ms)
        for p in prefix.swings
    ]
    full_prefix_points = [
        (p.index, p.price, p.kind, p.confirmed_at_index, p.confirmed_at_ms)
        for p in full.swings if p.confirmed_at_index < 5
    ]
    assert full_prefix_points == prefix_points


def test_malformed_none_candle_collection_returns_error_without_crashing():
    request = AnalysisRequest("TEST", "1m", 1, None)
    result = SwingEngine(2, 2).analyze(request)
    assert result.status == EngineStatus.ERROR
    assert "CANDLES_INVALID" in result.errors


def test_pivot_window_crossing_a_timeframe_gap_is_skipped_without_rejecting_batch():
    highs = [3, 4, 8, 5, 4, 5, 6]
    lows = [1, 2, 3, 2, 1, 2, 3]
    base = make_request(highs, lows)
    shifted = tuple(
        Candle(
            open_time_ms=c.open_time_ms + (60_000 if i >= 3 else 0),
            close_time_ms=c.close_time_ms + (60_000 if i >= 3 else 0),
            open=c.open, high=c.high, low=c.low, close=c.close, volume=c.volume,
        )
        for i, c in enumerate(base.candles)
    )
    request = AnalysisRequest("TEST", "1m", shifted[-1].close_time_ms, shifted)
    result = SwingEngine(2, 2).analyze(request)
    assert result.status == EngineStatus.VALID
    assert not [point for point in result.swings if point.index == 2]
    assert "SWING_WINDOW_CROSSES_DATA_GAP_SKIPPED" in result.warnings
