from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineResult, EngineStatus
from technical_brain.runner import run_analysis


def test_open_latest_candle_is_excluded_but_closed_history_reaches_engine():
    closed = Candle(0, 999, 10, 11, 9, 10.5, 100)
    forming = Candle(1000, 1999, 10.5, 12, 10, 11.5, 120)
    request = AnalysisRequest("SOLUSDT", "1s", 1500, (closed, forming))
    observed = {}

    def engine(prepared):
        observed["candles"] = prepared.candles
        return EngineResult(
            engine="test", version="1", status=EngineStatus.VALID,
            long_strength=6, short_strength=4,
        )

    result = run_analysis(request, [engine])
    assert observed["candles"] == (closed,)
    assert result.direction == Direction.LONG
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in result.warnings


def test_out_of_order_candles_are_sorted_before_analysis():
    first = Candle(0, 999, 10, 11, 9, 10.5, 100)
    second = Candle(1000, 1999, 10.5, 12, 10, 11.5, 120)
    request = AnalysisRequest("SOLUSDT", "1s", 2500, (second, first))
    seen = {}

    def engine(prepared):
        seen["times"] = tuple(c.open_time_ms for c in prepared.candles)
        return EngineResult(
            engine="test", version="1", status=EngineStatus.VALID,
            long_strength=6, short_strength=4,
        )

    result = run_analysis(request, [engine])
    assert seen["times"] == (0, 1000)
    assert "CANDLES_REORDERED_BY_OPEN_TIME" in result.warnings
    assert result.direction == Direction.LONG


def test_duplicate_timestamp_group_is_excluded_without_losing_other_candles():
    first = Candle(0, 999, 10, 11, 9, 10.5, 100)
    duplicate_a = Candle(1000, 1999, 10.5, 12, 10, 11.5, 120)
    duplicate_b = Candle(1000, 1999, 10.5, 13, 10, 12.5, 140)
    last = Candle(2000, 2999, 12.5, 13, 12, 12.8, 90)
    request = AnalysisRequest("SOLUSDT", "1s", 3500, (first, duplicate_a, duplicate_b, last))
    seen = {}

    def engine(prepared):
        seen["times"] = tuple(c.open_time_ms for c in prepared.candles)
        return EngineResult(
            engine="test", version="1", status=EngineStatus.VALID,
            long_strength=6, short_strength=4,
        )

    result = run_analysis(request, [engine])
    assert seen["times"] == (0, 2000)
    assert "CONFLICTING_DUPLICATE_GROUPS_EXCLUDED:1" in result.warnings
    assert result.direction == Direction.LONG


def test_one_malformed_candle_does_not_block_valid_history():
    valid = Candle(0, 999, 10, 11, 9, 10.5, 100)
    malformed = Candle(1000, 1999, 10.5, 10, 11, 11.5, 120)
    request = AnalysisRequest("SOLUSDT", "1s", 2500, (valid, malformed))
    seen = {}

    def engine(prepared):
        seen["candles"] = prepared.candles
        return EngineResult(
            engine="test", version="1", status=EngineStatus.VALID,
            long_strength=6, short_strength=4,
        )

    result = run_analysis(request, [engine])
    assert seen["candles"] == (valid,)
    assert "INVALID_CANDLES_EXCLUDED:1" in result.warnings
    assert result.direction == Direction.LONG


def test_entirely_open_batch_is_unavailable_with_reason():
    forming = Candle(1000, 1999, 10, 11, 9, 10.5, 100)
    result = run_analysis(AnalysisRequest("SOLUSDT", "1s", 1500, (forming,)))
    assert result.direction == Direction.UNAVAILABLE
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors["input_validation"]


def test_identical_duplicate_records_collapse_to_one_valid_candle():
    first = Candle(0, 999, 10, 11, 9, 10.5, 100)
    duplicate = Candle(0, 999, 10, 11, 9, 10.5, 100)
    last = Candle(1000, 1999, 10.5, 12, 10, 11.5, 120)
    request = AnalysisRequest("SOLUSDT", "1s", 2500, (first, duplicate, last))
    seen = {}

    def engine(prepared):
        seen["candles"] = prepared.candles
        return EngineResult(
            engine="test", version="1", status=EngineStatus.VALID,
            long_strength=6, short_strength=4,
        )

    result = run_analysis(request, [engine])
    assert seen["candles"] == (first, last)
    assert "IDENTICAL_DUPLICATE_GROUPS_COLLAPSED:1" in result.warnings
    assert result.direction == Direction.LONG
