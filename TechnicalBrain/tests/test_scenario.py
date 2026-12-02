from dataclasses import replace

from technical_brain.contracts import (
    AnalysisRequest, BrainResult, Candle, Direction, EngineStatus,
)
from technical_brain.mtf import MultiTimeframeAnalysis, TimeframeSnapshot
from technical_brain.scenario import ScenarioEngine


def make_base(direction="down"):
    closes = (
        [100, 105, 102, 108, 104, 110, 106, 112, 108, 111,
         107, 109, 105, 108, 104, 106, 103, 105, 102, 104,
         101, 103, 100, 102, 99, 101, 98, 100, 97, 99]
        if direction == "down"
        else
        [100, 95, 98, 92, 96, 90, 94, 88, 92, 89,
         93, 91, 95, 92, 96, 94, 97, 95, 98, 96,
         99, 97, 100, 98, 101, 99, 102, 100, 103, 101]
    )
    candles = tuple(
        Candle(
            open_time_ms=i * 3_600_000,
            close_time_ms=(i + 1) * 3_600_000 - 1,
            open=float(value),
            high=float(value) + 0.8,
            low=float(value) - 0.8,
            close=float(value),
            volume=100.0 + i,
        )
        for i, value in enumerate(closes)
    )
    return AnalysisRequest("SOLUSDT", "1h", candles[-1].close_time_ms, candles)


def make_mtf(base, direction):
    higher_candles = tuple(
        Candle(
            open_time_ms=i * 4 * 3_600_000,
            close_time_ms=(i + 1) * 4 * 3_600_000 - 1,
            open=100.0, high=102.0, low=98.0, close=101.0, volume=100.0,
        )
        for i in range(8)
    )
    higher = AnalysisRequest("SOLUSDT", "4h", base.as_of_ms, higher_candles)
    def brain_result(tf):
        return BrainResult(
            symbol="SOLUSDT", timeframe=tf, as_of_ms=base.as_of_ms,
            direction=direction, score=7.0, long_score=7.0 if direction == Direction.LONG else 3.0,
            short_score=3.0 if direction == Direction.LONG else 7.0,
            coverage=1.0, valid_engines=("trend",), abstentions={}, errors={},
            evidence=(),
        )
    snapshots = (
        TimeframeSnapshot("1h", base, brain_result("1h")),
        TimeframeSnapshot("4h", higher, brain_result("4h")),
    )
    return MultiTimeframeAnalysis(
        EngineStatus.VALID, direction,
        7.0 if direction == Direction.LONG else 3.0,
        3.0 if direction == Direction.LONG else 7.0,
        1.0, snapshots,
    )


def test_long_scenario_has_structural_invalidation_and_nearest_target():
    base = make_base("down")
    result = ScenarioEngine(left_bars=1, right_bars=1).analyze(
        base, make_mtf(base, Direction.LONG)
    )
    assert result.status == EngineStatus.VALID
    assert result.scenario.direction == Direction.LONG
    assert result.scenario.invalidation_price < result.scenario.entry_reference
    assert result.scenario.target_reference > result.scenario.entry_reference
    assert result.scenario.risk_distance > 0
    assert result.scenario.reward_risk_ratio > 0
    assert result.scenario.supporting_timeframes == ("1h", "4h")


def test_short_scenario_has_structural_invalidation_and_downside_target():
    base = make_base("up")
    result = ScenarioEngine(left_bars=1, right_bars=1).analyze(
        base, make_mtf(base, Direction.SHORT)
    )
    assert result.status == EngineStatus.VALID
    assert result.scenario.direction == Direction.SHORT
    assert result.scenario.invalidation_price > result.scenario.entry_reference
    assert result.scenario.target_reference < result.scenario.entry_reference
    assert result.scenario.risk_distance > 0
    assert result.scenario.reward_risk_ratio > 0


def test_neutral_mtf_does_not_force_a_directional_scenario():
    base = make_base("down")
    result = ScenarioEngine(left_bars=1, right_bars=1).analyze(
        base, make_mtf(base, Direction.NEUTRAL)
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.scenario is None
    assert result.abstain_reason == "MTF_DIRECTION_NOT_ACTIONABLE"


def test_scenario_rejects_mismatched_base_snapshot():
    base = make_base("down")
    mtf = make_mtf(base, Direction.LONG)
    altered = AnalysisRequest("SOLUSDT", "1h", base.as_of_ms - 1, base.candles)
    result = ScenarioEngine(left_bars=1, right_bars=1).analyze(
        altered, mtf
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "MTF_BASE_SNAPSHOT_MISMATCH"


def test_scenario_abstains_when_no_confirmed_swing_context_exists():
    candles = tuple(
        Candle(i * 3_600_000, (i + 1) * 3_600_000 - 1, 100.0, 101.0, 99.0, 100.0, 100.0)
        for i in range(30)
    )
    base = AnalysisRequest("SOLUSDT", "1h", candles[-1].close_time_ms, candles)
    result = ScenarioEngine(left_bars=1, right_bars=1).analyze(
        base, make_mtf(base, Direction.LONG)
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.scenario is None


def test_future_timeframe_snapshot_cannot_support_scenario():
    base = make_base("down")
    mtf = make_mtf(base, Direction.LONG)
    future_snapshot = mtf.snapshots[1]
    future_request = replace(future_snapshot.request, as_of_ms=base.as_of_ms + 1)
    future_result = replace(future_snapshot.result, as_of_ms=base.as_of_ms + 1)
    altered_mtf = replace(
        mtf,
        snapshots=(mtf.snapshots[0], replace(
            future_snapshot, request=future_request, result=future_result
        )),
    )
    result = ScenarioEngine(left_bars=1, right_bars=1).analyze(base, altered_mtf)
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "INSUFFICIENT_VALID_TIMEFRAME_SUPPORT"


def test_one_malformed_candle_does_not_discard_other_usable_history():
    base = make_base("down")
    broken = Candle(
        open_time_ms=base.candles[10].open_time_ms + 1000,
        close_time_ms=base.candles[10].open_time_ms + 2000,
        open=-1.0, high=1.0, low=0.0, close=1.0, volume=100.0,
    )
    raw = replace(base, candles=base.candles + (broken,))
    result = ScenarioEngine(left_bars=1, right_bars=1).analyze(
        raw, make_mtf(raw, Direction.LONG)
    )
    assert result.status == EngineStatus.VALID
    assert "INVALID_CANDLES_EXCLUDED:1" in result.warnings
