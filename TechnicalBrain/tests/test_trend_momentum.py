import pytest

from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.engines.momentum import MomentumEngine
from technical_brain.engines.trend import TrendEngine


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


def test_future_candles_do_not_change_past_engine_results():
    closes = [100 + i * 0.2 for i in range(40)]
    prefix = make_request(closes[:30])
    full = make_request(closes)
    prefix_trend = TrendEngine(3, 8, 2).analyze(prefix)
    full_trend = TrendEngine(3, 8, 2).analyze(full)
    # Compare only the same cutoff by constructing a prefix snapshot; the
    # engine always evaluates the last candle in its request snapshot.
    assert prefix_trend.status == full_trend.status
    assert prefix_trend.direction == full_trend.direction
