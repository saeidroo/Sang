from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.engines.liquidity import LiquiditySweepEngine
from technical_brain.engines.supply_demand import SupplyDemandEngine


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


def test_high_sweep_requires_close_back_below_confirmed_swing():
    request = make_request([
        (9, 10, 8, 9),
        (10, 12, 9, 11),
        (10, 11, 8.5, 10),
        (12, 13, 10.5, 11),
    ])
    result = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2).analyze(request)
    assert result.status == EngineStatus.VALID
    assert any(event.direction == Direction.SHORT for event in result.sweeps)
    assert result.sweeps[0].sweep_index == 3


def test_low_sweep_requires_close_back_above_confirmed_swing():
    request = make_request([
        (9, 10, 8, 9),
        (7, 9, 6, 7),
        (8, 10, 7, 9),
        (6, 8, 5, 8),
    ])
    result = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2).analyze(request)
    assert result.status == EngineStatus.VALID
    assert any(event.direction == Direction.LONG for event in result.sweeps)


def test_wick_break_without_close_reclaim_is_not_a_sweep():
    request = make_request([
        (9, 10, 8, 9), (10, 12, 9, 11), (10, 11, 8.5, 10),
        (12, 13, 10.5, 12.5),
    ])
    result = LiquiditySweepEngine(1, 1, 2).analyze(request)
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_CONFIRMED_LIQUIDITY_SWEEP"


def test_supply_demand_uses_confirmed_swing_low_and_future_retest_only():
    request = make_request([
        (9, 10, 8, 9), (7, 9, 6, 7), (8, 10, 7, 9),
        (10, 11, 9, 10.5),
    ])
    result = SupplyDemandEngine(left_bars=1, right_bars=1).analyze(request)
    demand = [zone for zone in result.active_zones if zone.direction == Direction.LONG]
    assert result.status == EngineStatus.VALID
    assert demand
    assert demand[0].pivot_index == 1
    assert demand[0].confirmed_at_index == 2


def test_supply_demand_touch_after_confirmation_marks_zone_mitigated():
    request = make_request([
        (9, 10, 8, 9), (7, 9, 6, 7), (8, 10, 7, 9),
        (7, 8, 5.5, 6.5),
    ])
    result = SupplyDemandEngine(left_bars=1, right_bars=1).analyze(request)
    demand = [zone for zone in result.zones if zone.direction == Direction.LONG and zone.pivot_index == 1]
    assert demand
    assert demand[0].touched_at_index == 3
    assert demand[0].mitigated_at_index == 3


def test_supply_demand_does_not_use_pre_confirmation_retest():
    request = make_request([
        (9, 10, 8, 9), (7, 9, 6, 7), (8, 10, 7, 9),
    ])
    result = SupplyDemandEngine(left_bars=1, right_bars=1).analyze(request)
    demand = next(zone for zone in result.zones if zone.direction == Direction.LONG)
    assert demand.touched_at_index is None
    assert demand.mitigated_at_index is None


def test_both_engines_are_runner_compatible():
    request = make_request([
        (9, 10, 8, 9), (7, 9, 6, 7), (8, 10, 7, 9), (10, 11, 9, 10.5),
    ])
    assert LiquiditySweepEngine(1, 1, 2)(request).engine == "liquidity_sweep"
    assert SupplyDemandEngine(1, 1)(request).engine == "supply_demand"



def test_old_liquidity_sweep_loses_directional_weight_as_market_moves_on():
    from technical_brain.engines.swing import SwingDetection, SwingPoint

    rows = [
        (100, 102, 99, 101),
        (101, 103, 100, 102),
        (100, 101, 98, 99),
        (99, 101, 98, 100),
        (100, 101, 94, 96),
        (96, 100, 95, 99),
    ]
    short_history = make_request(rows)
    long_history = make_request(rows + [(99, 101, 98, 100)] * 100)
    point = SwingPoint(
        index=2,
        price=95.0,
        kind="LOW",
        formed_at_ms=short_history.candles[2].close_time_ms,
        confirmed_at_index=3,
        confirmed_at_ms=short_history.candles[3].close_time_ms,
    )
    detection = SwingDetection(
        status=EngineStatus.VALID,
        swings=(point,),
        required_candles=3,
        available_candles=len(short_history.candles),
    )
    short_engine = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2)
    long_engine = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2)
    short_engine.swing_engine.analyze = lambda _request: detection
    long_engine.swing_engine.analyze = lambda _request: detection

    recent = short_engine.analyze(short_history)
    aged = long_engine.analyze(long_history)

    assert recent.status == aged.status == EngineStatus.VALID
    assert recent.sweeps[0].sweep_index == aged.sweeps[0].sweep_index == 4
    assert recent.long_strength > aged.long_strength
    assert aged.evidence[0].metadata["age_candles"] == 101



def test_supply_demand_records_invalidation_after_initial_mitigation():
    request = make_request([
        (9, 10, 8, 9),
        (7, 9, 6, 7),
        (8, 10, 7, 9),
        (7, 8, 6.5, 6.8),
        (5.5, 6.5, 5, 5.5),
    ])
    result = SupplyDemandEngine(left_bars=1, right_bars=1).analyze(request)
    demand = next(
        zone for zone in result.zones
        if zone.direction == Direction.LONG and zone.pivot_index == 1
    )
    assert demand.touched_at_index == 3
    assert demand.mitigated_at_index == 3
    assert demand.invalidated_at_index == 4


def test_supply_demand_invalidation_takes_precedence_over_same_candle_mitigation():
    request = make_request([
        (9, 10, 8, 9),
        (7, 9, 6, 7),
        (8, 10, 7, 9),
        (5.5, 8, 5, 5.5),
    ])
    result = SupplyDemandEngine(left_bars=1, right_bars=1).analyze(request)
    demand = next(
        zone for zone in result.zones
        if zone.direction == Direction.LONG and zone.pivot_index == 1
    )
    assert demand.touched_at_index == 3
    assert demand.invalidated_at_index == 3
    assert demand.mitigated_at_index is None



def test_high_level_gap_open_above_level_is_not_counted_as_wick_sweep():
    request = make_request([
        (9, 10, 8, 9),
        (10, 12, 9, 11),
        (10, 11, 8.5, 10),
        (12.5, 13, 11, 11.5),
    ])
    result = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2).analyze(request)
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_CONFIRMED_LIQUIDITY_SWEEP"


def test_low_level_gap_open_below_level_is_not_counted_as_wick_sweep():
    request = make_request([
        (9, 10, 8, 9),
        (7, 9, 6, 7),
        (8, 10, 7, 9),
        (5.5, 7, 5, 6.5),
    ])
    result = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2).analyze(request)
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_CONFIRMED_LIQUIDITY_SWEEP"


def test_distinct_fresh_liquidity_sweeps_accumulate_and_cap_at_ten():
    from technical_brain.engines.swing import SwingDetection, SwingPoint

    rows = []
    points = []
    for event_index in range(6):
        level = 99.0 - event_index
        pivot_index = event_index * 3
        rows.extend([
            (100.0, 101.0, level, 100.0),
            (100.0, 101.0, level + 0.5, 100.5),
            (100.0, 101.0, level - 1.0, level + 1.0),
        ])
    request = make_request(rows)
    for event_index in range(6):
        pivot_index = event_index * 3
        pivot = request.candles[pivot_index]
        confirming = request.candles[pivot_index + 1]
        points.append(SwingPoint(
            index=pivot_index,
            price=99.0 - event_index,
            kind="LOW",
            formed_at_ms=pivot.close_time_ms,
            confirmed_at_index=pivot_index + 1,
            confirmed_at_ms=confirming.close_time_ms,
        ))
    detection = SwingDetection(
        status=EngineStatus.VALID,
        swings=tuple(points),
        required_candles=3,
        available_candles=len(request.candles),
    )
    engine = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2)
    engine.swing_engine.analyze = lambda _request: detection

    result = engine.analyze(request)

    assert result.status == EngineStatus.VALID
    assert len(result.sweeps) == 6
    assert [event.sweep_index for event in result.sweeps] == [2, 5, 8, 11, 14, 17]
    assert result.long_strength == 10.0
    assert result.short_strength == 0.0

def test_multiple_same_direction_levels_swept_by_one_candle_count_once():
    from technical_brain.engines.swing import SwingDetection, SwingPoint

    request = make_request([
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.5, 100.5),
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 102.0, 97.0, 99.5),
    ])
    points = (
        SwingPoint(
            index=0, price=99.0, kind="LOW",
            formed_at_ms=request.candles[0].close_time_ms,
            confirmed_at_index=1,
            confirmed_at_ms=request.candles[1].close_time_ms,
        ),
        SwingPoint(
            index=1, price=98.0, kind="LOW",
            formed_at_ms=request.candles[1].close_time_ms,
            confirmed_at_index=2,
            confirmed_at_ms=request.candles[2].close_time_ms,
        ),
    )
    detection = SwingDetection(
        status=EngineStatus.VALID,
        swings=points,
        required_candles=3,
        available_candles=len(request.candles),
    )
    engine = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2)
    engine.swing_engine.analyze = lambda _request: detection

    result = engine.analyze(request)

    assert result.status == EngineStatus.VALID
    assert len(result.sweeps) == 1
    assert result.sweeps[0].sweep_index == 3
    assert result.sweeps[0].level_price == 99.0

def test_liquidity_sweep_score_is_bounded_and_evidence_matches_direction():
    request = make_request([
        (9, 10, 8, 9),
        (10, 12, 9, 11),
        (10, 11, 8.5, 10),
        (12, 13, 10.5, 11),
    ])
    result = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2).analyze(request)

    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.SHORT
    assert 0.0 <= result.long_strength <= 10.0
    assert 0.0 <= result.short_strength <= 10.0
    assert result.long_strength + result.short_strength == 10.0
    assert all(0.0 <= item.strength <= 1.0 for item in result.evidence)
    assert all(item.direction == result.direction.value for item in result.evidence)


def test_liquidity_sweep_runner_excludes_future_candles_from_sweep_history():
    from technical_brain.runner import run_analysis

    rows = [
        (9, 10, 8, 9),
        (10, 12, 9, 11),
        (10, 11, 8.5, 10),
        (12, 13, 10.5, 11),
        (10.5, 11.5, 10, 11),
    ]
    prefix = make_request(rows[:4])
    full = make_request(rows)
    with_future = AnalysisRequest(
        prefix.symbol, prefix.timeframe, prefix.as_of_ms, full.candles
    )
    engine = LiquiditySweepEngine(left_bars=1, right_bars=1, atr_period=2)

    direct = engine.analyze(with_future)
    assert direct.status == EngineStatus.ERROR
    assert direct.long_strength is None

    baseline = run_analysis(prefix, engines=[engine])
    filtered = run_analysis(with_future, engines=[engine])
    assert "liquidity_sweep" in baseline.valid_engines
    assert "liquidity_sweep" in filtered.valid_engines
    assert filtered.direction == baseline.direction
    assert filtered.score == baseline.score
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in filtered.warnings

def test_supply_demand_score_is_bounded_and_evidence_matches_direction():
    request = make_request([
        (9, 10, 8, 9),
        (7, 9, 6, 7),
        (8, 10, 7, 9),
        (10, 11, 9, 10.5),
    ])
    result = SupplyDemandEngine(left_bars=1, right_bars=1).analyze(request)

    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    assert 0.0 <= result.long_strength <= 10.0
    assert 0.0 <= result.short_strength <= 10.0
    assert result.long_strength + result.short_strength == 10.0
    assert all(0.0 <= item.strength <= 1.0 for item in result.evidence)
    assert all(item.direction == result.direction.value for item in result.evidence)


def test_supply_demand_runner_excludes_future_retests_at_requested_cutoff():
    from technical_brain.runner import run_analysis

    rows = [
        (9, 10, 8, 9),
        (7, 9, 6, 7),
        (8, 10, 7, 9),
        (10, 11, 9, 10.5),
        (7, 8, 5.5, 6.5),
    ]
    prefix = make_request(rows[:4])
    full = make_request(rows)
    with_future = AnalysisRequest(
        prefix.symbol, prefix.timeframe, prefix.as_of_ms, full.candles
    )
    engine = SupplyDemandEngine(left_bars=1, right_bars=1)

    direct = engine.analyze(with_future)
    assert direct.status == EngineStatus.ERROR
    assert direct.long_strength is None

    baseline = run_analysis(prefix, engines=[engine])
    filtered = run_analysis(with_future, engines=[engine])
    assert "supply_demand" in baseline.valid_engines
    assert "supply_demand" in filtered.valid_engines
    assert filtered.direction == baseline.direction
    assert filtered.score == baseline.score
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in filtered.warnings
