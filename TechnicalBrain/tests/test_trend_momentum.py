from dataclasses import replace

import pytest

from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.engines.momentum import MomentumEngine
from technical_brain.engines.trend import TrendEngine
from technical_brain.runner import run_analysis


def make_request(closes, *, as_of_offset=0):
    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=value * 0.999,
            high=value * 1.002,
            low=value * 0.998,
            close=value,
            volume=100.0,
        )
        for i, value in enumerate(closes)
    )
    return AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms + as_of_offset, candles)


def test_trend_engine_votes_long_on_persistent_rising_series():
    result = TrendEngine(fast_period=3, slow_period=6, slope_lookback=2).analyze(
        make_request([100 + i for i in range(20)])
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    assert result.long_strength > result.short_strength


def test_trend_engine_votes_short_on_persistent_falling_series():
    result = TrendEngine(fast_period=3, slow_period=6, slope_lookback=2).analyze(
        make_request([120 - i for i in range(20)])
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.SHORT
    assert result.short_strength > result.long_strength


def test_trend_engine_abstains_during_ema_warmup():
    result = TrendEngine(fast_period=3, slow_period=10).analyze(
        make_request([100, 101, 102, 103])
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.long_strength is None


def test_trend_engine_is_price_scale_invariant():
    base = TrendEngine(3, 6, 2).analyze(make_request([100 + i for i in range(20)]))
    scaled = TrendEngine(3, 6, 2).analyze(make_request([(100 + i) * 1000 for i in range(20)]))
    assert scaled.long_strength == pytest.approx(base.long_strength)
    assert scaled.short_strength == pytest.approx(base.short_strength)


def test_momentum_votes_long_on_rising_prices():
    result = MomentumEngine(rsi_period=5, roc_period=3).analyze(
        make_request([100 + i for i in range(12)])
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    assert result.long_strength > result.short_strength


def test_momentum_votes_short_on_falling_prices():
    result = MomentumEngine(rsi_period=5, roc_period=3).analyze(
        make_request([120 - i for i in range(12)])
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.SHORT
    assert result.short_strength > result.long_strength


def test_momentum_flat_market_is_neutral_not_arbitrary_direction():
    result = MomentumEngine(rsi_period=5, roc_period=3).analyze(
        make_request([100] * 12)
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.NEUTRAL
    assert result.long_strength == result.short_strength == 5.0


def test_momentum_abstains_when_history_is_short():
    result = MomentumEngine(rsi_period=14, roc_period=5).analyze(
        make_request([100, 101, 102, 103])
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.long_strength is None


def test_both_engines_return_runner_compatible_results():
    request = make_request([100 + i * 0.4 for i in range(40)])
    trend = TrendEngine(3, 8, 2)(request)
    momentum = MomentumEngine(5, 3)(request)
    assert trend.engine == "trend" and trend.status == EngineStatus.VALID
    assert momentum.engine == "momentum" and momentum.status == EngineStatus.VALID
    assert trend.long_strength is not None and momentum.long_strength is not None


def test_future_candles_do_not_change_same_cutoff_runner_result():
    closes = [100 + i * 0.2 for i in range(40)]
    prefix = make_request(closes[:30])
    all_candles = make_request(closes).candles
    full = AnalysisRequest(
        prefix.symbol,
        prefix.timeframe,
        prefix.as_of_ms,
        all_candles,
    )
    engine = TrendEngine(3, 8, 2)

    prefix_direct = engine.analyze(prefix)
    full_direct = engine.analyze(full)
    assert prefix_direct.status == EngineStatus.VALID
    # Direct engine calls reject a request containing candles beyond as_of.
    assert full_direct.status == EngineStatus.ERROR
    assert any("FUTURE_OR_OPEN_CANDLE" in error for error in full_direct.errors)

    prefix_runner = run_analysis(prefix, engines=[engine])
    full_runner = run_analysis(full, engines=[engine])
    assert "trend" in prefix_runner.valid_engines
    assert "trend" in full_runner.valid_engines
    assert full_runner.direction == prefix_runner.direction
    assert full_runner.score == pytest.approx(prefix_runner.score)
    assert full_runner.long_score == pytest.approx(prefix_runner.long_score)
    assert full_runner.short_score == pytest.approx(prefix_runner.short_score)
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in full_runner.warnings


def test_trend_engine_is_neutral_on_flat_series_after_full_warmup():
    result = TrendEngine(3, 6, 2).analyze(make_request([100.0] * 8))

    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.NEUTRAL
    assert result.long_strength == result.short_strength == 5.0


def test_trend_engine_waits_for_slow_ema_at_slope_lookback_index():
    engine = TrendEngine(3, 6, 2)
    before_required_history = engine.analyze(make_request([100 + i for i in range(7)]))
    first_valid_history = engine.analyze(make_request([100 + i for i in range(8)]))

    assert before_required_history.status == EngineStatus.ABSTAIN
    assert before_required_history.long_strength is None
    assert first_valid_history.status == EngineStatus.VALID


def test_trend_engine_keeps_usable_candles_across_a_gap_with_warning():
    base = make_request([100 + i * 0.5 for i in range(40)])
    candles = tuple(
        replace(
            candle,
            open_time_ms=candle.open_time_ms + (60_000 if index >= 20 else 0),
            close_time_ms=candle.close_time_ms + (60_000 if index >= 20 else 0),
        )
        for index, candle in enumerate(base.candles)
    )
    request = AnalysisRequest(base.symbol, base.timeframe, candles[-1].close_time_ms, candles)

    result = TrendEngine(3, 8, 2).analyze(request)

    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    assert any("GAP_DETECTED" in warning for warning in result.warnings)
    assert 0.0 <= result.long_strength <= 10.0
    assert 0.0 <= result.short_strength <= 10.0

@pytest.mark.parametrize(
    "closes",
    [
        [100.0] * 40,
        [100.0 * (1.0001 ** i) for i in range(40)],
        [100.0 * (0.9999 ** i) for i in range(40)],
        [100.0 * (1.002 ** i) for i in range(40)],
        [100.0 * (0.998 ** i) for i in range(40)],
    ],
)
def test_trend_score_remains_bounded_complementary_and_runner_consistent(closes):
    engine = TrendEngine(3, 8, 2)
    request = make_request(closes)
    analysis = engine.analyze(request)
    runner_result = engine(request)

    assert analysis.status == EngineStatus.VALID
    assert 0.0 <= analysis.long_strength <= 10.0
    assert 0.0 <= analysis.short_strength <= 10.0
    assert analysis.long_strength + analysis.short_strength == pytest.approx(10.0)
    assert len(analysis.evidence) == 1
    assert 0.0 <= analysis.evidence[0].strength <= 1.0
    assert analysis.evidence[0].direction == analysis.direction.value
    assert runner_result.long_strength == pytest.approx(analysis.long_strength)
    assert runner_result.short_strength == pytest.approx(analysis.short_strength)
    assert runner_result.status == analysis.status


def test_trend_direction_is_symmetric_for_small_percentage_moves():
    rising = TrendEngine(3, 8, 2).analyze(
        make_request([100.0 * (1.001 ** i) for i in range(40)])
    )
    falling = TrendEngine(3, 8, 2).analyze(
        make_request([100.0 * (0.999 ** i) for i in range(40)])
    )
    assert rising.status == falling.status == EngineStatus.VALID
    assert rising.direction == Direction.LONG
    assert falling.direction == Direction.SHORT
    assert rising.long_strength > 5.0
    assert falling.short_strength > 5.0


def test_trend_remains_bounded_with_alternating_noise_and_single_price_spike():
    closes = [100.0 * (1.0005 ** i) * (1.001 if i % 2 else 0.999) for i in range(39)]
    closes.append(closes[-1] * 1.08)
    result = TrendEngine(3, 8, 2).analyze(make_request(closes))
    assert result.status == EngineStatus.VALID
    assert 0.0 <= result.long_strength <= 10.0
    assert 0.0 <= result.short_strength <= 10.0
    assert result.long_strength + result.short_strength == pytest.approx(10.0)
    assert result.evidence[0].strength <= 1.0


def test_trend_candle_gap_changes_warning_not_bar_count_ema_semantics():
    closes = [100.0 * (1.0007 ** i) for i in range(40)]
    contiguous = make_request(closes)
    shifted = tuple(
        replace(candle,
                open_time_ms=candle.open_time_ms + (180_000 if index >= 20 else 0),
                close_time_ms=candle.close_time_ms + (180_000 if index >= 20 else 0))
        for index, candle in enumerate(contiguous.candles)
    )
    with_gap = AnalysisRequest(contiguous.symbol, contiguous.timeframe,
                               shifted[-1].close_time_ms, shifted)
    engine = TrendEngine(3, 8, 2)
    baseline = engine.analyze(contiguous)
    gapped = engine.analyze(with_gap)
    assert baseline.status == gapped.status == EngineStatus.VALID
    assert gapped.long_strength == pytest.approx(baseline.long_strength)
    assert gapped.short_strength == pytest.approx(baseline.short_strength)
    assert any("GAP_DETECTED" in warning for warning in gapped.warnings)


def test_trend_rejects_non_finite_market_data_without_fake_score():
    request = make_request([100.0 + i for i in range(20)])
    bad_last = replace(request.candles[-1], close=float("nan"))
    bad = replace(request, candles=(*request.candles[:-1], bad_last))
    result = TrendEngine(3, 8, 2).analyze(bad)
    assert result.status == EngineStatus.ERROR
    assert result.long_strength is None
    assert result.short_strength is None


def test_trend_runner_isolates_sibling_engine_exception():
    from technical_brain.contracts import EngineResult

    def broken_engine(_request):
        raise RuntimeError("injected failure")

    request = make_request([100.0 * (1.0005 ** i) for i in range(40)])
    result = run_analysis(request, engines=[broken_engine, TrendEngine(3, 8, 2)])
    assert "trend" in result.valid_engines
    assert result.errors
    assert result.direction == Direction.LONG



def test_trend_near_zero_drift_stays_neutral_at_direction_threshold():
    closes = [100.0 * (1.00000001 ** i) for i in range(40)]
    result = TrendEngine(3, 8, 2).analyze(make_request(closes))
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.NEUTRAL
    assert result.long_strength == pytest.approx(5.0)
    assert result.short_strength == pytest.approx(5.0)


def test_trend_extreme_finite_prices_fail_safe_without_non_finite_score():
    candles = tuple(
        Candle(i * 60_000, (i + 1) * 60_000 - 1,
               9.94e307, 1.0e308, 9.90e307, 9.95e307, 1.0)
        for i in range(40)
    )
    request = AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, candles)
    result = TrendEngine(3, 8, 2).analyze(request)
    assert result.status == EngineStatus.ERROR
    assert result.long_strength is None
    assert result.short_strength is None
    assert "NON_FINITE_TREND_FEATURE" in result.errors


@pytest.mark.parametrize(
    ("rate", "expected_direction"),
    [
        (1.000019, Direction.NEUTRAL),
        (1.000021, Direction.LONG),
        (1.0 / 1.000019, Direction.NEUTRAL),
        (1.0 / 1.000021, Direction.SHORT),
    ],
)
def test_trend_direction_changes_only_across_configured_deadband(rate, expected_direction):
    closes = [100.0 * (rate ** i) for i in range(40)]
    result = TrendEngine(3, 8, 2).analyze(make_request(closes))
    assert result.status == EngineStatus.VALID
    assert result.direction == expected_direction
    assert result.long_strength + result.short_strength == pytest.approx(10.0)


@pytest.mark.parametrize("bars_after_spike", [0, 1, 2, 3, 5, 8, 12])
def test_trend_outlier_response_is_directionally_symmetric(bars_after_spike):
    """Characterize mirrored positive/negative single-bar outliers at equal cutoffs."""
    baseline = [100.0] * 40
    positive = baseline.copy()
    positive[-1 - bars_after_spike] = 108.0
    negative = baseline.copy()
    negative[-1 - bars_after_spike] = 92.0

    positive_result = TrendEngine(3, 8, 2).analyze(make_request(positive))
    negative_result = TrendEngine(3, 8, 2).analyze(make_request(negative))

    assert positive_result.status == negative_result.status == EngineStatus.VALID
    assert positive_result.long_strength == pytest.approx(negative_result.short_strength)
    assert positive_result.short_strength == pytest.approx(negative_result.long_strength)
    assert positive_result.direction == {
        Direction.LONG: Direction.SHORT,
        Direction.SHORT: Direction.LONG,
        Direction.NEUTRAL: Direction.NEUTRAL,
    }[negative_result.direction]


@pytest.mark.parametrize(
    ("declining_bars", "expected_direction"),
    [(2, Direction.LONG), (3, Direction.SHORT), (4, Direction.SHORT), (5, Direction.SHORT)],
)
def test_trend_gradual_reversal_response_is_explicitly_characterized(
    declining_bars, expected_direction
):
    """Record the current EMA lag across a controlled rising-to-falling regime change."""
    rising = [100.0 + index * 0.5 for index in range(40)]
    peak = rising[-1]
    closes = rising + [peak - index * 0.5 for index in range(1, declining_bars + 1)]

    result = TrendEngine(3, 8, 2).analyze(make_request(closes))

    assert result.status == EngineStatus.VALID
    assert result.direction == expected_direction


@pytest.mark.parametrize(
    ("fast_period", "slow_period", "slope_lookback"),
    [(2, 5, 1), (3, 8, 2), (5, 13, 3), (8, 21, 5)],
)
@pytest.mark.parametrize(
    "closes",
    [
        [100.0 + (0.8 if index % 2 else -0.8) for index in range(60)],
        [100.0 + ((index % 8) - 4) * 0.35 for index in range(60)],
        [100.0 + ((index % 16) if index % 32 < 16 else 16 - (index % 16)) * 0.12
         for index in range(60)],
    ],
)
def test_trend_oscillatory_series_is_bounded_across_ema_configurations(
    fast_period, slow_period, slope_lookback, closes
):
    engine = TrendEngine(fast_period, slow_period, slope_lookback)
    request = make_request(closes)
    first = engine.analyze(request)
    repeated = engine.analyze(request)

    assert first.status == EngineStatus.VALID
    assert first.direction in (Direction.LONG, Direction.SHORT, Direction.NEUTRAL)
    assert 0.0 <= first.long_strength <= 10.0
    assert 0.0 <= first.short_strength <= 10.0
    assert first.long_strength + first.short_strength == pytest.approx(10.0)
    assert first.long_strength == pytest.approx(repeated.long_strength)
    assert first.short_strength == pytest.approx(repeated.short_strength)
    assert first.direction == repeated.direction
    assert first.evidence[0].direction == first.direction.value


@pytest.mark.parametrize(
    ("fast_period", "slow_period", "slope_lookback"),
    [(2, 5, 1), (3, 8, 2), (5, 13, 3), (8, 21, 5)],
)
def test_trend_parameter_changes_do_not_break_price_scale_invariance(
    fast_period, slow_period, slope_lookback
):
    closes = [100.0 + ((index % 11) - 5) * 0.17 for index in range(60)]
    engine = TrendEngine(fast_period, slow_period, slope_lookback)
    base = engine.analyze(make_request(closes))
    scaled = engine.analyze(make_request([value * 37.0 for value in closes]))

    assert base.status == scaled.status == EngineStatus.VALID
    assert scaled.long_strength == pytest.approx(base.long_strength)
    assert scaled.short_strength == pytest.approx(base.short_strength)
    assert scaled.direction == base.direction


@pytest.mark.parametrize(
    ("closes", "expected_direction"),
    [
        ([100.0] * 60, Direction.NEUTRAL),
        ([100.0 + (0.25 if index % 2 else -0.25) for index in range(60)],
         Direction.LONG),
    ],
)
def test_trend_prolonged_range_remains_valid_and_score_bounded(closes, expected_direction):
    """Characterize a mature range without requiring an invented breakout signal."""
    result = TrendEngine(3, 8, 2).analyze(make_request(closes))

    assert result.status == EngineStatus.VALID
    assert result.direction == expected_direction
    assert 0.0 <= result.long_strength <= 10.0
    assert 0.0 <= result.short_strength <= 10.0
    assert result.long_strength + result.short_strength == pytest.approx(10.0)


def test_trend_false_upside_and_downside_breakouts_are_mirrored():
    """A failed excursion followed by three closes back in-range exposes EMA memory."""
    range_closes = [100.0 + (0.2 if index % 2 else -0.2) for index in range(40)]
    false_up = range_closes + [102.0, 104.0, 108.0, 100.0, 100.0, 100.0]
    false_down = range_closes + [98.0, 96.0, 92.0, 100.0, 100.0, 100.0]

    up_result = TrendEngine(3, 8, 2).analyze(make_request(false_up))
    down_result = TrendEngine(3, 8, 2).analyze(make_request(false_down))

    assert up_result.status == down_result.status == EngineStatus.VALID
    assert up_result.direction == Direction.SHORT
    assert down_result.direction == Direction.LONG
    assert up_result.long_strength == pytest.approx(down_result.short_strength)
    assert up_result.short_strength == pytest.approx(down_result.long_strength)
    assert up_result.long_strength + up_result.short_strength == pytest.approx(10.0)


def test_trend_sustained_breakout_direction_is_detected_but_score_can_saturate():
    """Compare persistent closes outside the range with a failed excursion."""
    range_closes = [100.0 + (0.2 if index % 2 else -0.2) for index in range(40)]
    failed_up = range_closes + [102.0, 104.0, 108.0, 100.0, 100.0, 100.0]
    sustained_up = range_closes + [101.0, 102.0, 103.0, 104.0, 105.0, 106.0]
    sustained_down = range_closes + [99.0, 98.0, 97.0, 96.0, 95.0, 94.0]

    failed = TrendEngine(3, 8, 2).analyze(make_request(failed_up))
    held_up = TrendEngine(3, 8, 2).analyze(make_request(sustained_up))
    held_down = TrendEngine(3, 8, 2).analyze(make_request(sustained_down))

    assert failed.status == held_up.status == held_down.status == EngineStatus.VALID
    assert failed.direction == Direction.SHORT
    assert held_up.direction == Direction.LONG
    assert held_down.direction == Direction.SHORT
    assert held_up.long_strength > failed.long_strength
    # Both SHORT cases saturate at 10: score magnitude cannot rank their persistence.
    assert held_down.short_strength == failed.short_strength == 10.0

@pytest.mark.parametrize(
    "closes",
    [
        [100.0 + index for index in range(24)],
        [120.0 - index for index in range(24)],
        [100.0] * 24,
        [100.0 + (1.0 if index % 2 else -1.0) for index in range(24)],
    ],
)
def test_momentum_score_is_bounded_complementary_and_evidence_consistent(closes):
    engine = MomentumEngine(rsi_period=5, roc_period=3)
    result = engine.analyze(make_request(closes))

    assert result.status == EngineStatus.VALID
    assert 0.0 <= result.long_strength <= 10.0
    assert 0.0 <= result.short_strength <= 10.0
    assert result.long_strength + result.short_strength == pytest.approx(10.0)
    assert result.evidence[0].direction == result.direction.value
    assert 0.0 <= result.evidence[0].strength <= 1.0


def test_momentum_is_invariant_to_positive_price_scale():
    closes = [100.0 + index * 0.7 for index in range(30)]
    engine = MomentumEngine(rsi_period=5, roc_period=3)
    baseline = engine.analyze(make_request(closes))
    scaled = engine.analyze(make_request([value * 1000.0 for value in closes]))

    assert baseline.status == scaled.status == EngineStatus.VALID
    assert scaled.direction == baseline.direction
    assert scaled.long_strength == pytest.approx(baseline.long_strength)
    assert scaled.short_strength == pytest.approx(baseline.short_strength)
    assert scaled.rsi == pytest.approx(baseline.rsi)
    assert scaled.roc == pytest.approx(baseline.roc)


def test_momentum_direct_call_rejects_future_candle_but_runner_excludes_it():
    closes = [100.0 + index * 0.4 for index in range(30)]
    prefix = make_request(closes[:20])
    future_candles = make_request(closes).candles
    request_with_future = AnalysisRequest(
        prefix.symbol, prefix.timeframe, prefix.as_of_ms, future_candles
    )
    engine = MomentumEngine(rsi_period=5, roc_period=3)

    direct = engine.analyze(request_with_future)
    assert direct.status == EngineStatus.ERROR
    assert direct.long_strength is None
    assert any("FUTURE_OR_OPEN_CANDLE" in error for error in direct.errors)

    baseline_runner = run_analysis(prefix, engines=[engine])
    future_runner = run_analysis(request_with_future, engines=[engine])
    assert "momentum" in baseline_runner.valid_engines
    assert "momentum" in future_runner.valid_engines
    assert future_runner.direction == baseline_runner.direction
    assert future_runner.score == pytest.approx(baseline_runner.score)
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in future_runner.warnings


def test_momentum_keeps_valid_history_across_gap_and_reports_warning():
    base = make_request([100.0 + index * 0.5 for index in range(30)])
    shifted = tuple(
        replace(
            candle,
            open_time_ms=candle.open_time_ms + (120_000 if index >= 15 else 0),
            close_time_ms=candle.close_time_ms + (120_000 if index >= 15 else 0),
        )
        for index, candle in enumerate(base.candles)
    )
    request = AnalysisRequest(base.symbol, base.timeframe, shifted[-1].close_time_ms, shifted)

    result = MomentumEngine(rsi_period=5, roc_period=3).analyze(request)

    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    assert any("GAP_DETECTED" in warning for warning in result.warnings)
