from dataclasses import replace

from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.engines.context import FeatureContext, build_feature_context
from technical_brain.engines.market_structure import MarketStructureEngine
from technical_brain.engines.swing import SwingDetection, SwingPoint


def make_request(count=20):
    candles = tuple(
        Candle(
            open_time_ms=index * 60_000,
            close_time_ms=(index + 1) * 60_000 - 1,
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.0,
            volume=100.0,
        )
        for index in range(count)
    )
    return AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, candles)


def make_point(request, index, price, kind, confirmed_index=None, confirmed_at_ms=None):
    confirmed_index = index + 1 if confirmed_index is None else confirmed_index
    confirmed_at_ms = (
        request.candles[confirmed_index].close_time_ms
        if confirmed_at_ms is None else confirmed_at_ms
    )
    return SwingPoint(
        index=index,
        price=price,
        kind=kind,
        formed_at_ms=request.candles[index].close_time_ms,
        confirmed_at_index=confirmed_index,
        confirmed_at_ms=confirmed_at_ms,
    )


def make_detection(points, count=20):
    return SwingDetection(
        status=EngineStatus.VALID,
        swings=tuple(points),
        required_candles=3,
        available_candles=count,
    )


def make_context(request, *, atr_ready=True):
    context = build_feature_context(
        request,
        return_volatility_period=2,
        relative_volume_period=2,
        atr_period=3,
    )
    if atr_ready:
        return context
    return replace(context, atr_fraction=(None,) * len(request.candles))


def test_higher_high_and_higher_low_produce_long_structure_vote():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 7, 90.0, "LOW"),
        make_point(request, 10, 111.0, "HIGH"),
        make_point(request, 13, 91.0, "LOW"),
    )
    result = MarketStructureEngine(atr_period=3).analyze(
        request, swings=make_detection(points), context=make_context(request),
    )
    assert result.status == EngineStatus.VALID
    assert [item.label for item in result.labels] == ["HH", "HL"]
    assert result.direction == Direction.LONG
    assert result.long_strength == 7.0
    assert result.short_strength == 3.0


def test_lower_high_and_lower_low_produce_short_structure_vote():
    request = make_request()
    points = (
        make_point(request, 4, 111.0, "HIGH"),
        make_point(request, 7, 91.0, "LOW"),
        make_point(request, 10, 110.0, "HIGH"),
        make_point(request, 13, 90.0, "LOW"),
    )
    result = MarketStructureEngine(atr_period=3).analyze(
        request, swings=make_detection(points), context=make_context(request),
    )
    assert [item.label for item in result.labels] == ["LH", "LL"]
    assert result.direction == Direction.SHORT
    assert result.long_strength == 3.0
    assert result.short_strength == 7.0


def test_near_equal_high_is_not_misclassified_when_atr_is_available():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 10, 110.1, "HIGH"),
    )
    result = MarketStructureEngine(
        atr_period=3, equal_tolerance_atr=0.10,
    ).analyze(request, swings=make_detection(points), context=make_context(request))
    assert result.labels[0].label == "EQH"
    assert result.direction == Direction.NEUTRAL
    assert result.long_strength == result.short_strength == 5.0


def test_missing_atr_uses_exact_comparison_and_emits_warning():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 10, 111.0, "HIGH"),
    )
    result = MarketStructureEngine(atr_period=100).analyze(
        request, swings=make_detection(points), context=make_context(request, atr_ready=False),
    )
    assert result.labels[0].label == "HH"
    assert "ATR_UNAVAILABLE_EXACT_STRUCTURE_COMPARISON" in result.warnings


def test_unconfirmed_or_future_swing_is_not_used_for_structure():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(
            request, 10, 111.0, "HIGH",
            confirmed_index=11,
            confirmed_at_ms=request.as_of_ms + 1,
        ),
    )
    result = MarketStructureEngine(atr_period=3).analyze(
        request, swings=make_detection(points), context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "INSUFFICIENT_CONFIRMED_SWING_COMPARISONS"


def test_structure_abstains_when_only_one_pivot_of_each_kind_exists():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 7, 90.0, "LOW"),
    )
    result = MarketStructureEngine(atr_period=3).analyze(
        request, swings=make_detection(points), context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN


def test_feature_context_must_be_timestamp_aligned_with_request():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 10, 111.0, "HIGH"),
    )
    context = make_context(request)
    context = replace(
        context,
        timestamps_ms=tuple(value + 1 for value in context.timestamps_ms),
    )
    result = MarketStructureEngine(atr_period=3).analyze(
        request, swings=make_detection(points), context=context,
    )
    assert result.status == EngineStatus.ERROR
    assert "FEATURE_CONTEXT_TIMESTAMP_MISMATCH" in result.errors


def test_engine_callable_returns_runner_compatible_engine_result():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 10, 111.0, "HIGH"),
    )
    engine = MarketStructureEngine(atr_period=3)
    engine.swing_engine.analyze = lambda _request: make_detection(points)
    result = engine(request)
    assert result.engine == "market_structure"
    assert result.status == EngineStatus.VALID
    assert result.long_strength == 6.0


def test_non_finite_atr_tolerance_is_rejected():
    try:
        MarketStructureEngine(equal_tolerance_atr=float("inf"))
    except ValueError as exc:
        assert "non_negative" in str(exc)
    else:
        raise AssertionError("infinite ATR tolerance must be rejected")


def test_market_structure_integrates_with_real_swing_detector():
    highs = [8, 9, 12, 9, 8, 9, 13, 10, 9, 10, 14, 11, 10, 11, 12, 11, 10]
    lows = [5, 4, 3, 4, 5, 5, 4, 5, 6, 6, 5, 6, 7, 7, 6, 7, 8]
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
    result = MarketStructureEngine(
        left_bars=2, right_bars=2, atr_period=3,
    ).analyze(request)
    assert result.status == EngineStatus.VALID, (result.errors, result.warnings)
    assert any(label.label == "HH" for label in result.labels)
    assert any(label.label == "HL" for label in result.labels)


def test_zero_atr_falls_back_to_exact_comparison_with_warning():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 10, 111.0, "HIGH"),
    )
    context = make_context(request)
    context = replace(context, atr_fraction=(0.0,) * len(request.candles))
    result = MarketStructureEngine(atr_period=3).analyze(
        request, swings=make_detection(points), context=context,
    )
    assert result.labels[0].label == "HH"
    assert "ATR_UNAVAILABLE_EXACT_STRUCTURE_COMPARISON" in result.warnings


def test_swing_with_formed_timestamp_mismatch_is_not_used():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 10, 111.0, "HIGH"),
    )
    points = (replace(points[0], formed_at_ms=points[0].formed_at_ms - 1), points[1])
    result = MarketStructureEngine(atr_period=3).analyze(
        request, swings=make_detection(points), context=make_context(request),
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "INSUFFICIENT_CONFIRMED_SWING_COMPARISONS"



def test_structure_labels_are_ordered_by_confirmation_not_input_order():
    request = make_request()
    points = (
        make_point(request, 10, 111.0, "HIGH"),
        make_point(request, 13, 91.0, "LOW"),
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 7, 90.0, "LOW"),
    )
    result = MarketStructureEngine(atr_period=3).analyze(
        request, swings=make_detection(points), context=make_context(request),
    )
    assert result.status == EngineStatus.VALID
    assert [(label.kind, label.label, label.confirmed_at_index) for label in result.labels] == [
        ("HIGH", "HH", 11),
        ("LOW", "HL", 14),
    ]


def test_market_structure_labels_are_invariant_to_positive_price_scaling():
    request = make_request()
    points = (
        make_point(request, 4, 110.0, "HIGH"),
        make_point(request, 7, 90.0, "LOW"),
        make_point(request, 10, 111.0, "HIGH"),
        make_point(request, 13, 91.0, "LOW"),
    )
    base = MarketStructureEngine(atr_period=3).analyze(
        request, swings=make_detection(points), context=make_context(request),
    )

    factor = 37.5
    scaled_candles = tuple(
        replace(
            candle,
            open=candle.open * factor,
            high=candle.high * factor,
            low=candle.low * factor,
            close=candle.close * factor,
        )
        for candle in request.candles
    )
    scaled_request = replace(request, candles=scaled_candles)
    scaled_points = tuple(replace(point, price=point.price * factor) for point in points)
    scaled = MarketStructureEngine(atr_period=3).analyze(
        scaled_request,
        swings=make_detection(scaled_points),
        context=make_context(scaled_request),
    )

    assert base.status == scaled.status == EngineStatus.VALID
    assert [item.label for item in base.labels] == [item.label for item in scaled.labels]
    assert base.direction == scaled.direction
    assert base.long_strength == scaled.long_strength
    assert base.short_strength == scaled.short_strength
