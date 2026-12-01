from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.scenario import TechnicalScenario
from dataclasses import replace

from technical_brain.scenario_monitor import ScenarioMonitor, ScenarioState


def make_scenario(direction=Direction.LONG, target=110.0, symbol="SOLUSDT", timeframe="1h"):
    if direction == Direction.SHORT and target == 110.0:
        target = 90.0
    return TechnicalScenario(
        symbol=symbol,
        timeframe=timeframe,
        direction=direction,
        created_at_ms=999,
        entry_reference=100.0,
        invalidation_price=90.0 if direction == Direction.LONG else 110.0,
        target_reference=target,
        risk_distance=10.0,
        reward_distance=10.0 if target is not None else None,
        reward_risk_ratio=1.0 if target is not None else None,
        invalidation_swing_confirmed_at_ms=900,
        target_swing_confirmed_at_ms=950 if target is not None else None,
        supporting_timeframes=("1h", "4h"),
    )


def make_request(rows, symbol="SOLUSDT", timeframe="1h"):
    candles = tuple(
        Candle(
            open_time_ms=i * 3_600_000,
            close_time_ms=(i + 1) * 3_600_000 - 1,
            open=100.0,
            high=high,
            low=low,
            close=100.0,
            volume=100.0,
        )
        for i, (low, high) in enumerate(rows)
    )
    return AnalysisRequest(symbol, timeframe, candles[-1].close_time_ms, candles)


def test_long_target_reached_after_creation():
    request = make_request([(95.0, 105.0), (99.0, 111.0)])
    result = ScenarioMonitor().evaluate(make_scenario(), request)
    assert result.status == EngineStatus.VALID
    assert result.state == ScenarioState.TARGET_REACHED
    assert result.bars_checked == 2


def test_long_structural_invalidation_touched():
    request = make_request([(95.0, 105.0), (89.0, 101.0)])
    result = ScenarioMonitor().evaluate(make_scenario(), request)
    assert result.state == ScenarioState.INVALIDATED
    assert result.bars_checked == 2


def test_same_candle_target_and_invalidation_is_ambiguous():
    request = make_request([(89.0, 111.0)])
    result = ScenarioMonitor().evaluate(make_scenario(), request)
    assert result.state == ScenarioState.AMBIGUOUS
    assert result.reason == "TARGET_AND_INVALIDATION_TOUCHED_IN_SAME_CANDLE"


def test_short_target_and_invalidation_are_mirrored():
    scenario = make_scenario(Direction.SHORT)
    target_request = make_request([(95.0, 105.0), (89.0, 101.0)])
    result = ScenarioMonitor().evaluate(scenario, target_request)
    assert result.state == ScenarioState.TARGET_REACHED


def test_monitor_expires_at_maximum_bar_without_looking_ahead():
    request = make_request([(95.0, 105.0), (95.0, 105.0), (95.0, 111.0)])
    result = ScenarioMonitor(max_bars=2).evaluate(make_scenario(), request)
    assert result.state == ScenarioState.EXPIRED
    assert result.bars_checked == 2
    assert result.resolved_at_ms == request.candles[1].close_time_ms


def test_monitor_remains_active_when_no_level_touched():
    request = make_request([(95.0, 105.0)])
    result = ScenarioMonitor().evaluate(make_scenario(target=None), request)
    assert result.state == ScenarioState.ACTIVE
    assert result.bars_checked == 1


def test_monitor_rejects_different_symbol_or_timeframe():
    request = make_request([(95.0, 105.0)], symbol="ICPUSDT")
    result = ScenarioMonitor().evaluate(make_scenario(), request)
    assert result.status == EngineStatus.ERROR
    assert result.reason == "SCENARIO_MARKET_IDENTITY_MISMATCH"


def test_monitor_ignores_candles_that_close_after_asof():
    request = make_request([(95.0, 105.0), (95.0, 111.0)])
    limited = AnalysisRequest(
        request.symbol, request.timeframe,
        request.candles[0].close_time_ms,
        request.candles,
    )
    result = ScenarioMonitor().evaluate(make_scenario(), limited)
    assert result.state == ScenarioState.ACTIVE
    assert result.bars_checked == 1
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in result.warnings



def test_monitor_rejects_scenario_created_after_snapshot_asof():
    request = make_request([(95.0, 105.0)])
    future_scenario = replace(make_scenario(), created_at_ms=request.as_of_ms + 1)
    result = ScenarioMonitor().evaluate(future_scenario, request)
    assert result.status == EngineStatus.ERROR
    assert result.reason == "SCENARIO_CREATED_AFTER_MONITOR_AS_OF"
