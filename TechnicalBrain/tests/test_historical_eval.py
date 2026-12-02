from dataclasses import replace

import technical_brain.historical_eval as historical_eval
from technical_brain.contracts import (
    AnalysisRequest, BrainResult, Candle, Direction, EngineStatus,
)
from technical_brain.historical_eval import EvaluationConfig, evaluate_history
from technical_brain.engines.trend import TrendEngine


def make_request(count=8):
    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=100.0 + i,
            high=102.0 + i,
            low=99.0 + i,
            close=101.0 + i,
            volume=100.0,
        )
        for i in range(count)
    )
    return AnalysisRequest("SOLUSDT", "1m", candles[-1].close_time_ms, candles)


def brain_result(request, direction=Direction.LONG, score=7.0, coverage=1.0):
    return BrainResult(
        symbol=request.symbol, timeframe=request.timeframe,
        as_of_ms=request.as_of_ms, direction=direction, score=score,
        long_score=7.0 if direction == Direction.LONG else 3.0,
        short_score=3.0 if direction == Direction.LONG else 7.0,
        coverage=coverage, valid_engines=("trend",), abstentions={},
        errors={}, evidence=(),
    )


def test_evaluator_uses_only_prefix_and_enters_next_open(monkeypatch):
    request = make_request(7)
    observed = []

    def fake_runner(prefix):
        observed.append((len(prefix.candles), prefix.as_of_ms))
        return brain_result(prefix)

    monkeypatch.setattr(historical_eval, "run_analysis", fake_runner)
    result = evaluate_history(
        request, EvaluationConfig(min_history=3, horizon_bars=1)
    )
    assert result.status == EngineStatus.VALID
    assert len(result.trades) == 4
    assert observed == [
        (3, request.candles[2].close_time_ms),
        (4, request.candles[3].close_time_ms),
        (5, request.candles[4].close_time_ms),
        (6, request.candles[5].close_time_ms),
    ]
    assert all(
        item[0] <= len(request.candles) - 1 for item in observed
    )
    first = result.trades[0]
    assert first.signal_time_ms == request.candles[2].close_time_ms
    assert first.entry_time_ms == request.candles[3].open_time_ms
    assert first.entry_price == request.candles[3].open


def test_evaluator_applies_two_sided_fee_and_slippage(monkeypatch):
    request = make_request(5)
    monkeypatch.setattr(
        historical_eval, "run_analysis",
        lambda prefix: brain_result(prefix, Direction.LONG),
    )
    result = evaluate_history(
        request,
        EvaluationConfig(
            min_history=2, horizon_bars=1,
            fee_bps_per_side=5, slippage_bps_per_side=2,
        ),
    )
    assert result.trades
    assert result.trades[0].cost_return == 14 / 10000
    assert result.trades[0].net_return == (
        result.trades[0].gross_return - 14 / 10000
    )


def test_evaluator_counts_neutral_and_unavailable_as_abstentions(monkeypatch):
    request = make_request(6)
    calls = {"n": 0}

    def fake_runner(prefix):
        calls["n"] += 1
        direction = Direction.NEUTRAL if calls["n"] == 1 else Direction.UNAVAILABLE
        return replace(
            brain_result(prefix, direction, score=None),
            long_score=None if direction == Direction.UNAVAILABLE else 5.0,
            short_score=None if direction == Direction.UNAVAILABLE else 5.0,
        )

    monkeypatch.setattr(historical_eval, "run_analysis", fake_runner)
    result = evaluate_history(
        request, EvaluationConfig(min_history=2, horizon_bars=1)
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.trades == ()
    assert result.neutral == 1
    assert result.unavailable == 3
    assert result.abstained == 4


def test_evaluator_never_opens_overlapping_positions(monkeypatch):
    request = make_request(9)
    monkeypatch.setattr(
        historical_eval, "run_analysis",
        lambda prefix: brain_result(prefix, Direction.LONG),
    )
    result = evaluate_history(
        request, EvaluationConfig(min_history=2, horizon_bars=3)
    )
    assert len(result.trades) == 2
    assert result.skipped_overlap == 3
    assert result.trades[1].signal_time_ms == request.candles[4].close_time_ms
    assert result.trades[1].entry_time_ms == request.candles[5].open_time_ms
    assert result.trades[0].exit_time_ms < result.trades[1].entry_time_ms


def test_evaluator_is_deterministic_and_hashes_cleaned_data(monkeypatch):
    request = make_request(6)
    monkeypatch.setattr(
        historical_eval, "run_analysis",
        lambda prefix: brain_result(prefix, Direction.LONG),
    )
    config = EvaluationConfig(min_history=2, horizon_bars=1)
    first = evaluate_history(request, config)
    second = evaluate_history(request, config)
    assert first.dataset_sha256 == second.dataset_sha256
    assert len(first.dataset_sha256) == 64


def test_evaluator_validates_configuration():
    for kwargs in (
        {"min_history": 0},
        {"horizon_bars": True},
        {"fee_bps_per_side": -1},
        {"min_coverage": 1.1},
    ):
        try:
            EvaluationConfig(**kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid config accepted: {kwargs}")


def test_profit_factor_is_not_infinite_when_there_are_no_losses(monkeypatch):
    request = make_request(5)
    monkeypatch.setattr(
        historical_eval, "run_analysis",
        lambda prefix: brain_result(prefix, Direction.LONG),
    )
    result = evaluate_history(
        request, EvaluationConfig(min_history=2, horizon_bars=1)
    )
    assert result.profit_factor is None
    assert "PROFIT_FACTOR_UNDEFINED_NO_LOSSES" in result.warnings



def test_evaluator_skips_trade_horizons_crossing_missing_candle_intervals(monkeypatch):
    request = make_request(6)
    candles = list(request.candles)
    # Simulate one missing 1m candle before index 3 while keeping OHLCV valid.
    candles = [
        replace(
            candle,
            open_time_ms=candle.open_time_ms + 60_000,
            close_time_ms=candle.close_time_ms + 60_000,
        ) if index >= 3 else candle
        for index, candle in enumerate(candles)
    ]
    request = replace(
        request,
        as_of_ms=candles[-1].close_time_ms,
        candles=tuple(candles),
    )
    monkeypatch.setattr(
        historical_eval, "run_analysis",
        lambda prefix: brain_result(prefix, Direction.LONG),
    )
    result = evaluate_history(
        request, EvaluationConfig(min_history=2, horizon_bars=1)
    )
    assert result.status == EngineStatus.VALID
    assert len(result.trades) == 3
    assert result.unavailable == 1
    assert result.abstained == 1
    assert "HISTORICAL_GAP_CROSSED_TRADE_SKIPPED" in result.warnings
    assert all(
        trade.entry_time_ms - trade.signal_time_ms == 1
        for trade in result.trades
    )



def test_evaluator_can_measure_trend_engine_without_other_brain_engines():
    request = make_request(12)
    result = evaluate_history(
        request,
        EvaluationConfig(min_history=4, horizon_bars=1),
        engines=[TrendEngine(fast_period=2, slow_period=3, slope_lookback=1)],
    )
    assert result.status == EngineStatus.VALID
    assert result.trades
    assert all(trade.direction == Direction.LONG for trade in result.trades)
    assert result.candidate_bars == 8

def test_evaluator_applies_short_direction_sign_to_next_open_to_horizon_close_return(monkeypatch):
    request = make_request(6)
    monkeypatch.setattr(
        historical_eval, "run_analysis",
        lambda prefix: brain_result(prefix, Direction.SHORT),
    )
    result = evaluate_history(
        request, EvaluationConfig(min_history=2, horizon_bars=1)
    )

    assert result.status == EngineStatus.VALID
    assert result.trades
    for trade in result.trades:
        raw_return = (trade.exit_price - trade.entry_price) / trade.entry_price
        assert trade.direction == Direction.SHORT
        assert trade.gross_return == -raw_return
        assert trade.net_return == trade.gross_return - trade.cost_return
