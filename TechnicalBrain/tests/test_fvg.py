from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.engines.fvg import FVGEngine


def make_request(rows):
    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=row[0], high=row[1], low=row[2], close=row[3], volume=100.0,
        )
        for i, row in enumerate(rows)
    )
    return AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, candles)


def test_bullish_fvg_is_detected_and_unfilled_zone_votes_long():
    request = make_request([
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
        (104, 106, 103.5, 105),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    bullish = [zone for zone in result.active_zones if zone.direction == Direction.LONG]
    assert result.status == EngineStatus.VALID
    assert len(bullish) >= 1
    assert result.direction == Direction.LONG
    assert bullish[0].lower == 101
    assert bullish[0].upper == 103


def test_bearish_fvg_is_detected_and_votes_short():
    request = make_request([
        (100, 101, 99, 100),
        (99, 100, 97, 98),
        (96, 97, 95, 96),
        (96, 96.5, 94, 95),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    assert result.status == EngineStatus.VALID
    assert any(zone.direction == Direction.SHORT for zone in result.active_zones)
    assert result.direction == Direction.SHORT


def test_fvg_touch_and_fill_only_scan_after_confirmation():
    request = make_request([
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
        (103, 104, 102, 103.5),
        (100, 102, 99, 101),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.LONG and z.formed_at_index == 2)
    assert zone.touched_at_index == 3
    assert zone.filled_at_index == 4


def test_formation_candles_do_not_count_as_touch_or_fill():
    request = make_request([
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.LONG)
    assert zone.touched_at_index is None
    assert zone.filled_at_index is None


def test_fully_filled_fvg_abstains_when_no_other_active_zone():
    request = make_request([
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
        (102, 104, 100, 101),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_ACTIVE_FVG_ZONES"


def test_fvg_callable_is_runner_compatible():
    request = make_request([
        (100, 101, 99, 100), (100, 102, 99, 101),
        (103, 105, 103, 104), (104, 106, 103.5, 105),
    ])
    assert FVGEngine(0.001)(request).engine == "fvg"



def test_bullish_fvg_exact_upper_boundary_counts_as_touch_not_fill():
    request = make_request([
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
        (103, 104, 103, 103.5),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.LONG and z.formed_at_index == 2)
    assert zone.touched_at_index == 3
    assert zone.filled_at_index is None


def test_bearish_fvg_exact_lower_boundary_counts_as_touch_not_fill():
    request = make_request([
        (100, 101, 99, 100),
        (99, 100, 97, 98),
        (96, 97, 95, 96),
        (96, 97, 96, 96.5),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.SHORT and z.formed_at_index == 2)
    assert zone.touched_at_index == 3
    assert zone.filled_at_index is None


def test_fvg_does_not_form_across_missing_timeframe_candle():
    request = make_request([
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
    ])
    shifted = tuple(
        Candle(
            open_time_ms=c.open_time_ms + (60_000 if index >= 1 else 0),
            close_time_ms=c.close_time_ms + (60_000 if index >= 1 else 0),
            open=c.open, high=c.high, low=c.low, close=c.close, volume=c.volume,
        )
        for index, c in enumerate(request.candles)
    )
    request = AnalysisRequest("TESTUSDT", "1m", shifted[-1].close_time_ms, shifted)
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    assert result.status == EngineStatus.ABSTAIN
    assert not result.zones
    assert result.abstain_reason == "NO_ACTIVE_FVG_ZONES"


def test_fvg_invalidation_takes_precedence_over_same_candle_full_fill():
    request = make_request([
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
        (98, 102, 97, 98),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.LONG)
    assert zone.touched_at_index == 3
    assert zone.invalidated_at_index == 3
    assert zone.filled_at_index is None


def test_bearish_fvg_invalidation_takes_precedence_over_same_candle_full_fill():
    request = make_request([
        (100, 101, 99, 100),
        (99, 100, 97, 98),
        (96, 97, 95, 96),
        (98, 100, 96, 100),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.SHORT)
    assert zone.touched_at_index == 3
    assert zone.invalidated_at_index == 3
    assert zone.filled_at_index is None


def test_fvg_fill_is_terminal_and_later_close_through_does_not_rewrite_it():
    request = make_request([
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
        (103, 104, 100, 102),
        (100, 102, 99, 100),
    ])
    result = FVGEngine(min_gap_fraction=0.001).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.LONG and z.formed_at_index == 2)
    assert zone.filled_at_index == 3
    assert zone.invalidated_at_index is None

def test_fvg_score_is_bounded_complementary_and_evidence_consistent():
    bullish = make_request([
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
        (104, 106, 103.5, 105),
    ])
    bearish = make_request([
        (100, 101, 99, 100),
        (99, 100, 97, 98),
        (96, 97, 95, 96),
        (96, 96.5, 94, 95),
    ])
    for request, expected in ((bullish, Direction.LONG), (bearish, Direction.SHORT)):
        result = FVGEngine(min_gap_fraction=0.001).analyze(request)
        assert result.status == EngineStatus.VALID
        assert result.direction == expected
        assert 0.0 <= result.long_strength <= 10.0
        assert 0.0 <= result.short_strength <= 10.0
        assert result.long_strength + result.short_strength == 10.0
        assert all(0.0 <= item.strength <= 1.0 for item in result.evidence)
        assert all(item.direction == expected.value for item in result.evidence)


def test_fvg_runner_excludes_future_candles_from_zone_lifecycle():
    from technical_brain.runner import run_analysis

    rows = [
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (103, 105, 103, 104),
        (103, 104, 100, 102),
    ]
    prefix = make_request(rows[:3])
    full = make_request(rows)
    with_future = AnalysisRequest(
        prefix.symbol, prefix.timeframe, prefix.as_of_ms, full.candles
    )
    engine = FVGEngine(min_gap_fraction=0.001)

    direct = engine.analyze(with_future)
    assert direct.status == EngineStatus.ERROR
    assert direct.long_strength is None

    baseline = run_analysis(prefix, engines=[engine])
    filtered = run_analysis(with_future, engines=[engine])
    assert "fvg" in baseline.valid_engines
    assert "fvg" in filtered.valid_engines
    assert filtered.direction == baseline.direction
    assert filtered.score == baseline.score
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in filtered.warnings
