from dataclasses import replace

from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.engines.bos_choch import BOSCHOCHEngine
from technical_brain.engines.context import build_feature_context
from technical_brain.engines.market_structure import MarketStructureAnalysis, StructureLabel
from technical_brain.engines.swing import SwingDetection, SwingPoint
from technical_brain.runner import run_analysis


def make_request(*, breakout_index=None, breakout_close=None, breakout_high=None):
    candles = []
    for index in range(15):
        open_price = 100.0
        close_price = 100.0
        high = 101.0
        low = 99.0
        if index == breakout_index:
            close_price = breakout_close
            high = max(101.0, breakout_high if breakout_high is not None else breakout_close)
            low = min(99.0, breakout_close)
        candles.append(Candle(
            open_time_ms=index * 60_000,
            close_time_ms=(index + 1) * 60_000 - 1,
            open=open_price,
            high=high,
            low=low,
            close=close_price,
            volume=100.0,
        ))
    return AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, tuple(candles))


def make_swing(request, kind, price, *, pivot=3, confirmed=4):
    return SwingPoint(
        index=pivot,
        price=price,
        kind=kind,
        formed_at_ms=request.candles[pivot].close_time_ms,
        confirmed_at_index=confirmed,
        confirmed_at_ms=request.candles[confirmed].close_time_ms,
    )


def make_detection(point):
    return SwingDetection(
        status=EngineStatus.VALID,
        swings=(point,),
        required_candles=5,
        available_candles=15,
    )


def make_structure(request, label="HH", confirmed_index=7):
    structure_label = StructureLabel(
        kind="HIGH",
        label=label,
        price=110.0,
        previous_price=109.0,
        pivot_index=6,
        confirmed_at_index=confirmed_index,
        confirmed_at_ms=request.candles[confirmed_index].close_time_ms,
        normalized_delta_atr=0.5,
    )
    return MarketStructureAnalysis(
        status=EngineStatus.VALID,
        labels=(structure_label,),
        direction=Direction.LONG if label in ("HH", "HL") else Direction.SHORT,
        long_strength=6.0 if label in ("HH", "HL") else 4.0,
        short_strength=4.0 if label in ("HH", "HL") else 6.0,
    )


def make_context(request, *, zero_atr=False):
    context = build_feature_context(
        request, return_volatility_period=2,
        relative_volume_period=2, atr_period=3,
    )
    if zero_atr:
        context = replace(context, atr_fraction=(0.0,) * len(request.candles))
    return context


def test_close_break_aligned_with_prior_bias_is_bos():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request,
        swings=make_detection(point),
        structure=make_structure(request, "HH"),
        context=make_context(request),
    )
    assert result.status == EngineStatus.VALID
    assert result.events[0].event_type == "BOS"
    assert result.events[0].direction == Direction.LONG
    assert result.events[0].break_index == 10


def test_break_against_prior_bias_is_choch():
    request = make_request(breakout_index=10, breakout_close=94.0)
    point = make_swing(request, "LOW", 95.0)
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request,
        swings=make_detection(point),
        structure=make_structure(request, "HH"),
        context=make_context(request),
    )
    assert result.events[0].event_type == "CHOCH"
    assert result.events[0].direction == Direction.SHORT


def test_break_without_prior_direction_is_reported_as_breakout_not_guessed():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    no_structure = MarketStructureAnalysis(
        status=EngineStatus.ABSTAIN,
        labels=(),
        direction=Direction.UNAVAILABLE,
        long_strength=None,
        short_strength=None,
        abstain_reason="NO_STRUCTURE_LABELS",
    )
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=no_structure, context=make_context(request),
    )
    assert result.events[0].event_type == "BREAKOUT"
    assert result.events[0].prior_bias == Direction.NEUTRAL


def test_wick_through_level_without_close_confirmation_is_ignored():
    request = make_request(breakout_index=10, breakout_close=100.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=make_structure(request), context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_CONFIRMED_STRUCTURE_BREAK"


def test_break_before_swing_confirmation_is_ignored():
    request = make_request(breakout_index=4, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0, confirmed=5)
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=make_structure(request), context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN


def test_atr_buffer_filters_tiny_close_break():
    request = make_request(breakout_index=10, breakout_close=105.05, breakout_high=106.0)
    point = make_swing(request, "HIGH", 105.0)
    result = BOSCHOCHEngine(atr_period=3, breakout_buffer_atr=0.10).analyze(
        request, swings=make_detection(point),
        structure=make_structure(request), context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN


def test_missing_atr_falls_back_to_exact_close_break_with_warning():
    request = make_request(breakout_index=10, breakout_close=105.01, breakout_high=106.0)
    point = make_swing(request, "HIGH", 105.0)
    result = BOSCHOCHEngine(atr_period=3, breakout_buffer_atr=0.10).analyze(
        request, swings=make_detection(point),
        structure=make_structure(request), context=make_context(request, zero_atr=True),
    )
    assert result.status == EngineStatus.VALID
    assert result.events[0].buffer_atr is None
    assert "ATR_UNAVAILABLE_EXACT_BREAK_COMPARISON" in result.warnings


def test_feature_context_timestamp_mismatch_is_an_error():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    context = make_context(request)
    context = replace(context, timestamps_ms=tuple(t + 1 for t in context.timestamps_ms))
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=make_structure(request), context=context,
    )
    assert result.status == EngineStatus.ERROR
    assert "FEATURE_CONTEXT_TIMESTAMP_MISMATCH" in result.errors


def test_callable_returns_runner_compatible_engine_result():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    engine = BOSCHOCHEngine(atr_period=3)
    engine.swing_engine.analyze = lambda _request: make_detection(point)
    engine.market_structure_engine.analyze = lambda *_args, **_kwargs: make_structure(request)
    result = engine(request)
    assert result.engine == "bos_choch"
    assert result.status == EngineStatus.VALID
    assert result.long_strength == 6.0


def test_only_first_break_of_each_swing_is_reported():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    candles = list(request.candles)
    candles[11] = Candle(
        open_time_ms=candles[11].open_time_ms,
        close_time_ms=candles[11].close_time_ms,
        open=100.0, high=108.0, low=99.0, close=107.0, volume=100.0,
    )
    request = AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, tuple(candles))
    point = make_swing(request, "HIGH", 105.0)
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=make_structure(request), context=make_context(request),
    )
    assert len(result.events) == 1
    assert result.events[0].break_index == 10


def test_one_candle_crossing_multiple_high_levels_counts_only_nearest_level():
    request = make_request(breakout_index=10, breakout_close=108.0, breakout_high=109.0)
    nearer = make_swing(request, "HIGH", 105.0, pivot=3, confirmed=4)
    farther = make_swing(request, "HIGH", 103.0, pivot=2, confirmed=4)
    detection = SwingDetection(
        status=EngineStatus.VALID,
        swings=(farther, nearer),
        required_candles=5,
        available_candles=15,
    )
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=detection,
        structure=make_structure(request), context=make_context(request),
    )
    assert len(result.events) == 1
    assert result.events[0].level_price == 105.0


def test_swing_with_confirmation_timestamp_mismatch_is_ignored():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    point = replace(point, confirmed_at_ms=point.confirmed_at_ms - 1)
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=make_structure(request), context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_CONFIRMED_STRUCTURE_BREAK"


def test_bos_choch_runs_end_to_end_with_real_swing_and_market_structure():
    highs = [8, 9, 12, 9, 8, 9, 13, 10, 9, 10, 14, 11, 10, 11, 12, 11, 10, 11, 12, 13, 16, 17]
    lows = [5, 4, 3, 4, 5, 5, 4, 5, 6, 6, 5, 6, 7, 7, 6, 7, 8, 8, 7, 7, 13, 14]
    candles = tuple(
        Candle(
            open_time_ms=index * 60_000,
            close_time_ms=(index + 1) * 60_000 - 1,
            open=(high + low) / 2,
            high=high,
            low=low,
            close=(high + low) / 2,
            volume=100.0,
        )
        for index, (high, low) in enumerate(zip(highs, lows))
    )
    request = AnalysisRequest("WAVEUSDT", "1m", candles[-1].close_time_ms, candles)
    result = BOSCHOCHEngine(
        left_bars=2, right_bars=2, atr_period=3,
    ).analyze(request)
    assert result.status == EngineStatus.VALID, (result.errors, result.warnings)
    assert any(event.direction == Direction.LONG for event in result.events)
    assert any(event.event_type in ("BOS", "CHOCH", "BREAKOUT") for event in result.events)


def test_misaligned_structure_label_cannot_create_false_bos_or_choch():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    structure = make_structure(request, "HH")
    invalid_label = replace(
        structure.labels[0],
        confirmed_at_ms=request.candles[6].close_time_ms,
    )
    structure = replace(structure, labels=(invalid_label,))
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=structure, context=make_context(request),
    )
    assert result.events[0].event_type == "BREAKOUT"
    assert "INVALID_OR_FUTURE_STRUCTURE_LABEL_IGNORED" in result.warnings


def test_bos_after_a_timeframe_gap_is_not_assigned_a_fabricated_break_time():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    shifted = tuple(
        replace(
            candle,
            open_time_ms=candle.open_time_ms + (60_000 if index >= 8 else 0),
            close_time_ms=candle.close_time_ms + (60_000 if index >= 8 else 0),
        )
        for index, candle in enumerate(request.candles)
    )
    request = AnalysisRequest("TESTUSDT", "1m", shifted[-1].close_time_ms, shifted)
    point = make_swing(request, "HIGH", 105.0)
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=make_structure(request, "HH"), context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_CONFIRMED_STRUCTURE_BREAK"
    assert "BOS_AFTER_DATA_GAP_UNVERIFIABLE" in result.warnings


def test_bos_rejects_swing_with_mismatched_formed_timestamp():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = replace(make_swing(request, "HIGH", 105.0), formed_at_ms=1)
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=make_structure(request, "HH"), context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_CONFIRMED_STRUCTURE_BREAK"


def test_structure_label_with_pivot_after_confirmation_cannot_supply_prior_bias():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    structure = make_structure(request, "HH", confirmed_index=7)
    invalid_label = replace(structure.labels[0], pivot_index=9)
    structure = replace(structure, labels=(invalid_label,))
    result = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(point),
        structure=structure, context=make_context(request),
    )
    assert result.status == EngineStatus.VALID
    assert result.events[0].event_type == "BREAKOUT"
    assert result.events[0].prior_bias == Direction.NEUTRAL
    assert "INVALID_OR_FUTURE_STRUCTURE_LABEL_IGNORED" in result.warnings



def test_long_break_at_exact_level_without_buffer_is_not_confirmed():
    request = make_request(breakout_index=10, breakout_close=105.0, breakout_high=106.0)
    point = make_swing(request, "HIGH", 105.0)
    result = BOSCHOCHEngine(atr_period=3, breakout_buffer_atr=0.0).analyze(
        request,
        swings=make_detection(point),
        structure=make_structure(request, "HH"),
        context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_CONFIRMED_STRUCTURE_BREAK"


def test_short_break_at_exact_level_without_buffer_is_not_confirmed():
    request = make_request(breakout_index=10, breakout_close=95.0)
    point = make_swing(request, "LOW", 95.0)
    result = BOSCHOCHEngine(atr_period=3, breakout_buffer_atr=0.0).analyze(
        request,
        swings=make_detection(point),
        structure=make_structure(request, "LH"),
        context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "NO_CONFIRMED_STRUCTURE_BREAK"



def test_confirmed_break_is_invariant_to_positive_price_scaling():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    base_point = make_swing(request, "HIGH", 105.0)
    base = BOSCHOCHEngine(atr_period=3).analyze(
        request, swings=make_detection(base_point),
        structure=make_structure(request, "HH"), context=make_context(request),
    )

    scaled_candles = tuple(
        Candle(
            open_time_ms=c.open_time_ms,
            close_time_ms=c.close_time_ms,
            open=c.open * 25.0,
            high=c.high * 25.0,
            low=c.low * 25.0,
            close=c.close * 25.0,
            volume=c.volume,
        )
        for c in request.candles
    )
    scaled_request = AnalysisRequest(
        request.symbol, request.timeframe, request.as_of_ms, scaled_candles,
    )
    scaled_point = make_swing(scaled_request, "HIGH", 105.0 * 25.0)
    scaled = BOSCHOCHEngine(atr_period=3).analyze(
        scaled_request, swings=make_detection(scaled_point),
        structure=make_structure(scaled_request, "HH"),
        context=make_context(scaled_request),
    )

    assert base.status == scaled.status == EngineStatus.VALID
    assert [
        (event.event_type, event.direction, event.break_index)
        for event in base.events
    ] == [
        (event.event_type, event.direction, event.break_index)
        for event in scaled.events
    ]


def test_appending_post_cutoff_candles_does_not_rewrite_prior_bos_event():
    full_request = make_request(
        breakout_index=10, breakout_close=106.0, breakout_high=107.0,
    )
    prefix_candles = full_request.candles[:11]
    prefix_request = AnalysisRequest(
        full_request.symbol,
        full_request.timeframe,
        prefix_candles[-1].close_time_ms,
        prefix_candles,
    )

    def analyze(request):
        point = make_swing(request, "HIGH", 105.0)
        return BOSCHOCHEngine(atr_period=3).analyze(
            request,
            swings=make_detection(point),
            structure=make_structure(request, "HH"),
            context=make_context(request),
        )

    prefix_result = analyze(prefix_request)
    full_result = analyze(full_request)

    def prior_events(result):
        return [
            (
                event.event_type, event.direction, event.level_price,
                event.break_close, event.swing_confirmed_at_ms,
                event.break_index, event.break_at_ms, event.prior_bias,
            )
            for event in result.events
            if event.break_at_ms <= prefix_request.as_of_ms
        ]

    assert prefix_result.status == EngineStatus.VALID
    assert prior_events(prefix_result) == prior_events(full_result)

def test_malformed_injected_swing_points_are_ignored_without_poisoning_valid_points():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    valid_point = make_swing(request, "HIGH", 105.0)
    malformed_price = replace(valid_point, price=float("nan"))
    malformed_index = replace(valid_point, index=3.5)
    detection = replace(
        make_detection(valid_point),
        swings=(malformed_price, malformed_index, valid_point),
    )

    result = BOSCHOCHEngine(atr_period=3).analyze(
        request,
        swings=detection,
        structure=make_structure(request, "HH"),
        context=make_context(request),
    )

    assert result.status == EngineStatus.VALID
    assert len(result.events) == 1
    assert result.events[0].level_price == 105.0
    assert "INVALID_SWING_POINT_IGNORED" in result.warnings

def test_malformed_injected_structure_labels_are_ignored_without_poisoning_valid_labels():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    structure = make_structure(request, "HH", confirmed_index=7)
    valid_label = structure.labels[0]
    malformed_index = replace(valid_label, confirmed_at_index=7.5)
    malformed_name = replace(valid_label, label="UNKNOWN")
    structure = replace(
        structure,
        labels=(malformed_index, malformed_name, valid_label),
    )

    result = BOSCHOCHEngine(atr_period=3).analyze(
        request,
        swings=make_detection(point),
        structure=structure,
        context=make_context(request),
    )

    assert result.status == EngineStatus.VALID
    assert len(result.events) == 1
    assert result.events[0].event_type == "BOS"
    assert result.events[0].prior_bias == Direction.LONG
    assert "INVALID_OR_FUTURE_STRUCTURE_LABEL_IGNORED" in result.warnings


def test_malformed_injected_atr_fraction_falls_back_without_crashing():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    context = make_context(request)
    malformed_atr = list(context.atr_fraction)
    malformed_atr[10] = "not-a-number"
    context = replace(context, atr_fraction=tuple(malformed_atr))

    result = BOSCHOCHEngine(atr_period=3).analyze(
        request,
        swings=make_detection(point),
        structure=make_structure(request, "HH"),
        context=context,
    )

    assert result.status == EngineStatus.VALID
    assert len(result.events) == 1
    assert result.events[0].level_price == 105.0
    assert result.events[0].buffer_atr is None
    assert "ATR_UNAVAILABLE_EXACT_BREAK_COMPARISON" in result.warnings


def test_abstained_structure_context_cannot_supply_stale_prior_bias():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    stale_bullish_label = make_structure(request, "HH").labels
    abstained_structure = MarketStructureAnalysis(
        status=EngineStatus.ABSTAIN,
        labels=stale_bullish_label,
        direction=Direction.UNAVAILABLE,
        long_strength=None,
        short_strength=None,
        abstain_reason="INSUFFICIENT_CONFIRMED_SWING_COMPARISONS",
    )

    result = BOSCHOCHEngine(atr_period=3).analyze(
        request,
        swings=make_detection(point),
        structure=abstained_structure,
        context=make_context(request),
    )

    assert result.status == EngineStatus.VALID
    assert len(result.events) == 1
    assert result.events[0].event_type == "BREAKOUT"
    assert result.events[0].prior_bias == Direction.NEUTRAL
    assert "STRUCTURE_CONTEXT_ABSTAINED_PRIOR_BIAS_UNAVAILABLE" in result.warnings


def test_multiple_long_levels_broken_on_one_candle_keep_nearest_level_only():
    request = make_request(breakout_index=10, breakout_close=110.0, breakout_high=111.0)
    farther = make_swing(request, "HIGH", 105.0)
    nearer = make_swing(request, "HIGH", 108.0)
    detection = replace(make_detection(farther), swings=(farther, nearer))

    result = BOSCHOCHEngine(
        atr_period=3, breakout_buffer_atr=0.0,
    ).analyze(
        request,
        swings=detection,
        structure=make_structure(request, "HH"),
        context=make_context(request),
    )

    assert result.status == EngineStatus.VALID
    assert len(result.events) == 1
    assert result.events[0].direction == Direction.LONG
    assert result.events[0].level_price == 108.0


def test_multiple_short_levels_broken_on_one_candle_keep_nearest_level_only():
    request = make_request(breakout_index=10, breakout_close=90.0)
    farther = make_swing(request, "LOW", 95.0)
    nearer = make_swing(request, "LOW", 92.0)
    detection = replace(make_detection(farther), swings=(farther, nearer))

    result = BOSCHOCHEngine(
        atr_period=3, breakout_buffer_atr=0.0,
    ).analyze(
        request,
        swings=detection,
        structure=make_structure(request, "LH"),
        context=make_context(request),
    )

    assert result.status == EngineStatus.VALID
    assert len(result.events) == 1
    assert result.events[0].direction == Direction.SHORT
    assert result.events[0].level_price == 92.0



def test_bos_choch_executes_through_runner_without_losing_its_vote():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    engine = BOSCHOCHEngine(atr_period=3)
    engine.swing_engine.analyze = lambda _request: make_detection(point)
    engine.market_structure_engine.analyze = lambda *_args, **_kwargs: make_structure(request, "HH")

    result = run_analysis(request, engines=[engine])

    assert "bos_choch" in result.valid_engines
    assert "bos_choch" not in result.errors
    assert any(item.code == "BOS" for item in result.evidence)



def test_distinct_levels_broken_on_consecutive_closes_remain_separate_ordered_events():
    base = make_request()
    candles = list(base.candles)
    candles[10] = replace(candles[10], high=107.0, close=106.0)
    candles[11] = replace(candles[11], high=110.0, close=109.0)
    request = AnalysisRequest(base.symbol, base.timeframe, candles[-1].close_time_ms, tuple(candles))
    lower = make_swing(request, "HIGH", 105.0, pivot=3, confirmed=4)
    higher = make_swing(request, "HIGH", 108.0, pivot=2, confirmed=4)
    detection = replace(make_detection(lower), swings=(higher, lower))

    result = BOSCHOCHEngine(atr_period=3, breakout_buffer_atr=0.0).analyze(
        request,
        swings=detection,
        structure=make_structure(request, "HH"),
        context=make_context(request),
    )

    assert result.status == EngineStatus.VALID
    assert [(event.level_price, event.break_index, event.direction) for event in result.events] == [
        (105.0, 10, Direction.LONG),
        (108.0, 11, Direction.LONG),
    ]
    assert result.direction == Direction.LONG


def test_opposite_breaks_across_consecutive_closes_preserve_conflict_as_neutral():
    base = make_request()
    candles = list(base.candles)
    candles[10] = replace(candles[10], high=107.0, close=106.0)
    candles[11] = replace(candles[11], low=93.0, close=94.0)
    request = AnalysisRequest(base.symbol, base.timeframe, candles[-1].close_time_ms, tuple(candles))
    high_level = make_swing(request, "HIGH", 105.0, pivot=3, confirmed=4)
    low_level = make_swing(request, "LOW", 95.0, pivot=2, confirmed=4)
    detection = replace(make_detection(high_level), swings=(high_level, low_level))

    result = BOSCHOCHEngine(atr_period=3, breakout_buffer_atr=0.0).analyze(
        request,
        swings=detection,
        structure=make_structure(request, "HH"),
        context=make_context(request),
    )

    assert result.status == EngineStatus.VALID
    assert [(event.direction, event.break_index) for event in result.events] == [
        (Direction.LONG, 10),
        (Direction.SHORT, 11),
    ]
    assert result.direction == Direction.NEUTRAL
    assert result.long_strength == result.short_strength == 5.0


def test_conflicting_structure_labels_at_same_confirmation_time_are_order_independent():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    base_structure = make_structure(request, "HH", confirmed_index=7)
    bullish_label = base_structure.labels[0]
    bearish_label = replace(
        bullish_label,
        kind="LOW",
        label="LL",
        price=90.0,
        previous_price=91.0,
    )
    engine = BOSCHOCHEngine(atr_period=3, breakout_buffer_atr=0.0)

    forward = engine.analyze(
        request,
        swings=make_detection(point),
        structure=replace(base_structure, labels=(bullish_label, bearish_label)),
        context=make_context(request),
    )
    reversed_order = engine.analyze(
        request,
        swings=make_detection(point),
        structure=replace(base_structure, labels=(bearish_label, bullish_label)),
        context=make_context(request),
    )

    assert forward.status == reversed_order.status == EngineStatus.VALID
    assert forward.events[0].prior_bias == reversed_order.events[0].prior_bias == Direction.NEUTRAL
    assert forward.events[0].event_type == reversed_order.events[0].event_type == "BREAKOUT"
    assert forward.direction == reversed_order.direction == Direction.LONG


def test_duplicate_injected_swing_point_does_not_double_count_one_break():
    request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(request, "HIGH", 105.0)
    detection = replace(make_detection(point), swings=(point, point))

    result = BOSCHOCHEngine(atr_period=3, breakout_buffer_atr=0.0).analyze(
        request,
        swings=detection,
        structure=make_structure(request, "HH"),
        context=make_context(request),
    )

    assert result.status == EngineStatus.VALID
    assert len(result.events) == 1
    assert result.events[0].swing_index == point.index
    assert result.direction == Direction.LONG
    assert result.long_strength == 6.0
    assert result.short_strength == 4.0


def test_multiple_historical_cutoffs_do_not_expose_or_rewrite_future_bos_events():
    full_request = make_request(breakout_index=10, breakout_close=106.0, breakout_high=107.0)
    point = make_swing(full_request, "HIGH", 105.0)
    engine = BOSCHOCHEngine(atr_period=3, breakout_buffer_atr=0.0)
    full_result = engine.analyze(
        full_request,
        swings=make_detection(point),
        structure=make_structure(full_request, "HH", confirmed_index=7),
        context=make_context(full_request),
    )
    assert full_result.status == EngineStatus.VALID

    for candle_count in (8, 10, 11, 12, 15):
        candles = full_request.candles[:candle_count]
        snapshot = AnalysisRequest(
            full_request.symbol,
            full_request.timeframe,
            candles[-1].close_time_ms,
            candles,
        )
        snapshot_point = make_swing(snapshot, "HIGH", 105.0)
        snapshot_result = engine.analyze(
            snapshot,
            swings=make_detection(snapshot_point),
            structure=make_structure(snapshot, "HH", confirmed_index=7),
            context=make_context(snapshot),
        )
        visible_full_events = [
            (event.event_type, event.direction, event.break_index, event.break_at_ms)
            for event in full_result.events
            if event.break_at_ms <= snapshot.as_of_ms
        ]
        snapshot_events = [
            (event.event_type, event.direction, event.break_index, event.break_at_ms)
            for event in snapshot_result.events
        ]
        assert snapshot_events == visible_full_events
