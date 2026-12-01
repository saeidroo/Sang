from technical_brain.contracts import AnalysisRequest, Candle, EngineStatus
from technical_brain.engines.swing import SwingEngine


def make_request(highs, lows, *, as_of=None):
    candles = []
    for index, (high, low) in enumerate(zip(highs, lows)):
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


def test_unconfirmed_right_edge_pivot_is_not_emitted():
    highs = [3, 4, 8, 5, 4, 5]
    lows = [1, 2, 3, 2, 1, 2]
    result = SwingEngine(left_bars=2, right_bars=2).analyze(make_request(highs, lows))
    assert all(point.index != 5 for point in result.swings)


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
    request = make_request([3, 4, 8, 5, 4, 5, 6], [1, 2, 3, 2, 1, 2, 3],
                           as_of=100_000)
    result = SwingEngine(left_bars=2, right_bars=2).analyze(request)
    assert result.status == EngineStatus.ERROR
    assert any("FUTURE_OR_OPEN_CANDLE" in error for error in result.errors)


def test_bad_window_parameters_are_rejected():
    try:
        SwingEngine(left_bars=0, right_bars=2)
    except ValueError as exc:
        assert "at_least_1" in str(exc)
    else:
        raise AssertionError("zero left_bars must be rejected")
