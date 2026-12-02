from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.engines.order_block import OrderBlockEngine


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


def test_bullish_order_block_uses_last_bearish_candle_before_displacement():
    request = make_request([
        (101, 102, 99, 100),
        (103, 105, 102, 104),
        (104, 106, 103, 105),
    ])
    result = OrderBlockEngine(confirmation_window=2, atr_period=2, displacement_atr=0.2).analyze(request)
    bullish = [zone for zone in result.active_zones if zone.direction == Direction.LONG]
    assert result.status == EngineStatus.VALID
    assert bullish
    assert bullish[0].source_index == 0
    assert bullish[0].confirmed_at_index == 1


def test_bearish_order_block_uses_last_bullish_candle_before_displacement():
    request = make_request([
        (100, 102, 99, 101),
        (98, 99, 96, 97),
        (97, 98, 95, 96),
    ])
    result = OrderBlockEngine(confirmation_window=2, atr_period=2, displacement_atr=0.2).analyze(request)
    assert result.status == EngineStatus.VALID
    assert any(zone.direction == Direction.SHORT for zone in result.active_zones)


def test_order_block_touch_and_mitigation_only_after_confirmation():
    request = make_request([
        (101, 102, 99, 100),
        (103, 105, 102, 104),
        (101, 103, 100, 102),
        (98, 100, 97, 99),
    ])
    result = OrderBlockEngine(confirmation_window=2, atr_period=2, displacement_atr=0.2).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.LONG and z.source_index == 0)
    assert zone.touched_at_index == 2
    assert zone.mitigated_at_index == 3


def test_pre_confirmation_candles_cannot_touch_order_block():
    request = make_request([
        (101, 102, 99, 100),
        (103, 105, 102, 104),
    ])
    result = OrderBlockEngine(confirmation_window=2, atr_period=2, displacement_atr=0.2).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.LONG)
    assert zone.touched_at_index is None
    assert zone.mitigated_at_index is None


def test_order_block_falls_back_when_atr_warmup_missing():
    request = make_request([
        (101, 102, 99, 100),
        (103, 105, 102, 104),
    ])
    result = OrderBlockEngine(confirmation_window=2, atr_period=20).analyze(request)
    assert result.status == EngineStatus.VALID
    assert "ORDER_BLOCK_ATR_UNAVAILABLE_RELATIVE_FALLBACK" in result.warnings


def test_order_block_callable_is_runner_compatible():
    request = make_request([
        (101, 102, 99, 100), (103, 105, 102, 104), (104, 106, 103, 105),
    ])
    assert OrderBlockEngine(2, 2, 0.2)(request).engine == "order_block"


def test_order_block_does_not_confirm_across_missing_timeframe_candle():
    request = make_request([
        (101, 102, 99, 100),
        (103, 105, 102, 104),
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
    result = OrderBlockEngine(
        confirmation_window=2, atr_period=2, displacement_atr=0.2,
    ).analyze(request)
    assert result.status == EngineStatus.ABSTAIN
    assert not result.zones
    assert result.abstain_reason == "NO_ACTIVE_ORDER_BLOCK"


def test_order_block_invalidation_takes_precedence_over_same_candle_mitigation():
    request = make_request([
        (101, 102, 99, 100),
        (103, 105, 102, 104),
        (98, 100, 97, 98),
    ])
    result = OrderBlockEngine(
        confirmation_window=2, atr_period=2, displacement_atr=0.2,
    ).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.LONG)
    assert zone.touched_at_index == 2
    assert zone.invalidated_at_index == 2
    assert zone.mitigated_at_index is None


def test_bearish_order_block_invalidation_takes_precedence_over_same_candle_mitigation():
    request = make_request([
        (100, 102, 99, 101),
        (98, 99, 96, 97),
        (100, 103, 98, 103),
    ])
    result = OrderBlockEngine(
        confirmation_window=2, atr_period=2, displacement_atr=0.2,
    ).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.SHORT)
    assert zone.touched_at_index == 2
    assert zone.invalidated_at_index == 2
    assert zone.mitigated_at_index is None


def test_order_block_mitigation_is_terminal_and_later_close_through_does_not_rewrite_it():
    request = make_request([
        (101, 102, 99, 100),
        (103, 105, 102, 104),
        (100, 103, 98, 100),
        (98, 100, 97, 98),
    ])
    result = OrderBlockEngine(
        confirmation_window=2, atr_period=2, displacement_atr=0.2,
    ).analyze(request)
    zone = next(z for z in result.zones if z.direction == Direction.LONG and z.source_index == 0)
    assert zone.mitigated_at_index == 2
    assert zone.invalidated_at_index is None

def test_order_block_score_is_bounded_complementary_and_evidence_consistent():
    bullish = make_request([
        (101, 102, 99, 100),
        (103, 105, 102, 104),
        (104, 106, 103, 105),
    ])
    bearish = make_request([
        (100, 102, 99, 101),
        (98, 99, 96, 97),
        (97, 98, 95, 96),
    ])
    engine = OrderBlockEngine(confirmation_window=2, atr_period=2, displacement_atr=0.2)
    for request, expected in ((bullish, Direction.LONG), (bearish, Direction.SHORT)):
        result = engine.analyze(request)
        assert result.status == EngineStatus.VALID
        assert result.direction == expected
        assert 0.0 <= result.long_strength <= 10.0
        assert 0.0 <= result.short_strength <= 10.0
        assert result.long_strength + result.short_strength == 10.0
        assert all(0.0 <= item.strength <= 1.0 for item in result.evidence)
        assert all(item.direction == expected.value for item in result.evidence)


def test_order_block_runner_excludes_future_candles_from_zone_lifecycle():
    from technical_brain.runner import run_analysis

    rows = [
        (101, 102, 99, 100),
        (103, 105, 102, 104),
        (100, 103, 98, 100),
    ]
    prefix = make_request(rows[:2])
    full = make_request(rows)
    with_future = AnalysisRequest(
        prefix.symbol, prefix.timeframe, prefix.as_of_ms, full.candles
    )
    engine = OrderBlockEngine(confirmation_window=2, atr_period=2, displacement_atr=0.2)

    direct = engine.analyze(with_future)
    assert direct.status == EngineStatus.ERROR
    assert direct.long_strength is None

    baseline = run_analysis(prefix, engines=[engine])
    filtered = run_analysis(with_future, engines=[engine])
    assert "order_block" in baseline.valid_engines
    assert "order_block" in filtered.valid_engines
    assert filtered.direction == baseline.direction
    assert filtered.score == baseline.score
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in filtered.warnings
