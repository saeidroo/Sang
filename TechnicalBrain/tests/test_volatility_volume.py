import pytest

from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.engines.volatility import VolatilityEngine
from technical_brain.engines.volume import VolumeEngine


def make_request(closes, *, volumes=None, ranges=None):
    volumes = volumes or [100.0] * len(closes)
    ranges = ranges or [1.0] * len(closes)
    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=closes[i],
            high=max(closes[i], closes[i] + ranges[i]),
            low=min(closes[i], closes[i] - ranges[i]),
            close=closes[i],
            volume=volumes[i],
        )
        for i in range(len(closes))
    )
    return AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, candles)


def test_volume_flow_votes_long_and_short_symmetrically():
    rising = VolumeEngine(lookback=5, relative_volume_period=3).analyze(
        make_request([100 + i for i in range(10)])
    )
    falling = VolumeEngine(lookback=5, relative_volume_period=3).analyze(
        make_request([120 - i for i in range(10)])
    )
    assert rising.status == falling.status == EngineStatus.VALID
    assert rising.direction == Direction.LONG
    assert falling.direction == Direction.SHORT
    assert rising.long_strength == falling.short_strength


def test_volume_flow_abstains_when_window_has_zero_volume():
    result = VolumeEngine(lookback=3).analyze(
        make_request([100, 101, 102, 103], volumes=[0, 0, 0, 0])
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.long_strength is None


def test_volume_flow_does_not_abstain_when_relative_volume_warmup_missing():
    result = VolumeEngine(lookback=3, relative_volume_period=20).analyze(
        make_request([100, 101, 102, 103, 104])
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    assert "RELATIVE_VOLUME_UNAVAILABLE_FLOW_ONLY" in result.warnings


def test_volatility_abstains_until_atr_baseline_is_ready():
    result = VolatilityEngine(atr_period=3, baseline_period=5, return_lookback=2).analyze(
        make_request([100 + i for i in range(6)])
    )
    assert result.status == EngineStatus.ABSTAIN
    assert result.long_strength is None


def test_volatility_engine_votes_neutral_in_compressed_stable_market():
    result = VolatilityEngine(atr_period=3, baseline_period=5, return_lookback=2).analyze(
        make_request([100.0] * 20)
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.NEUTRAL
    assert result.long_strength == result.short_strength == 5.0


def test_volatility_expansion_uses_price_direction_for_vote():
    closes = [100.0] * 30 + [101.0, 103.0, 106.0]
    ranges = [0.2] * 30 + [1.0, 2.0, 3.0]
    result = VolatilityEngine(atr_period=3, baseline_period=5, return_lookback=2).analyze(
        make_request(closes, ranges=ranges)
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    assert result.expansion_ratio > 1.10


def test_engines_are_runner_compatible():
    request = make_request([100 + i * 0.5 for i in range(40)])
    assert VolumeEngine(5, 5)(request).engine == "volume"
    assert VolatilityEngine(3, 5, 2)(request).engine == "volatility"



def test_volume_flow_skips_gap_transition_without_rejecting_valid_window():
    candles = []
    opens = [0, 60_000, 120_000, 240_000, 300_000, 360_000]
    closes = [100.0, 101.0, 102.0, 90.0, 91.0, 92.0]
    for opened, close in zip(opens, closes):
        candles.append(Candle(
            open_time_ms=opened,
            close_time_ms=opened + 59_999,
            open=close,
            high=close + 1.0,
            low=close - 1.0,
            close=close,
            volume=100.0,
        ))
    request = AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, tuple(candles))

    result = VolumeEngine(lookback=5).analyze(request)

    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    assert "VOLUME_FLOW_GAP_TRANSITIONS_SKIPPED:1" in result.warnings
    assert result.signed_volume_imbalance == 1.0


def test_volume_flow_abstains_if_every_transition_in_window_crosses_a_gap():
    candles = []
    opens = [0, 120_000, 240_000, 360_000]
    for index, opened in enumerate(opens):
        close = 100.0 + index
        candles.append(Candle(
            open_time_ms=opened,
            close_time_ms=opened + 59_999,
            open=close,
            high=close + 1.0,
            low=close - 1.0,
            close=close,
            volume=100.0,
        ))
    request = AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, tuple(candles))

    result = VolumeEngine(lookback=3).analyze(request)

    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "VOLUME_FLOW_NO_CONTIGUOUS_TRANSITIONS"

def test_volatility_scores_are_bounded_complementary_and_direction_consistent():
    engine = VolatilityEngine(atr_period=3, baseline_period=5, return_lookback=2)
    scenarios = (
        ([100.0] * 30 + [101.0, 103.0, 106.0], [0.2] * 30 + [1.0, 2.0, 3.0], Direction.LONG),
        ([100.0] * 30 + [99.0, 97.0, 94.0], [0.2] * 30 + [1.0, 2.0, 3.0], Direction.SHORT),
        ([100.0] * 35, [0.2] * 35, Direction.NEUTRAL),
    )
    for closes, ranges, expected in scenarios:
        result = engine.analyze(make_request(closes, ranges=ranges))
        assert result.status == EngineStatus.VALID
        assert result.direction == expected
        assert 0.0 <= result.long_strength <= 10.0
        assert 0.0 <= result.short_strength <= 10.0
        assert result.long_strength + result.short_strength == 10.0
        assert result.evidence[0].direction == expected.value


def test_volatility_features_and_scores_are_price_scale_invariant():
    closes = [100.0] * 30 + [101.0, 103.0, 106.0]
    ranges = [0.2] * 30 + [1.0, 2.0, 3.0]
    engine = VolatilityEngine(atr_period=3, baseline_period=5, return_lookback=2)
    baseline = engine.analyze(make_request(closes, ranges=ranges))
    scaled = engine.analyze(
        make_request(
            [value * 1000.0 for value in closes],
            ranges=[value * 1000.0 for value in ranges],
        )
    )

    assert baseline.status == scaled.status == EngineStatus.VALID
    assert scaled.direction == baseline.direction
    assert scaled.long_strength == baseline.long_strength
    assert scaled.short_strength == baseline.short_strength
    assert scaled.expansion_ratio == pytest.approx(baseline.expansion_ratio)
    assert scaled.return_fraction == pytest.approx(baseline.return_fraction)


def test_volatility_runner_excludes_future_candles_at_requested_cutoff():
    from technical_brain.runner import run_analysis

    closes = [100.0 + index * 0.2 for index in range(40)]
    prefix = make_request(closes[:30], ranges=[0.5] * 30)
    all_request = make_request(closes, ranges=[0.5] * 40)
    with_future = AnalysisRequest(
        prefix.symbol, prefix.timeframe, prefix.as_of_ms, all_request.candles
    )
    engine = VolatilityEngine(atr_period=3, baseline_period=5, return_lookback=2)

    direct = engine.analyze(with_future)
    assert direct.status == EngineStatus.ERROR
    assert direct.long_strength is None

    baseline = run_analysis(prefix, engines=[engine])
    filtered = run_analysis(with_future, engines=[engine])
    assert "volatility" in baseline.valid_engines
    assert "volatility" in filtered.valid_engines
    assert filtered.direction == baseline.direction
    assert filtered.score == baseline.score
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in filtered.warnings

def test_volume_scores_are_bounded_complementary_and_evidence_consistent():
    engine = VolumeEngine(lookback=5, relative_volume_period=3)
    for closes in (
        [100.0 + index for index in range(12)],
        [120.0 - index for index in range(12)],
        [100.0] * 12,
        [100.0 + (1.0 if index % 2 else -1.0) for index in range(12)],
    ):
        result = engine.analyze(make_request(closes))
        assert result.status == EngineStatus.VALID
        assert 0.0 <= result.long_strength <= 10.0
        assert 0.0 <= result.short_strength <= 10.0
        assert result.long_strength + result.short_strength == 10.0
        assert result.evidence[0].direction == result.direction.value
        assert 0.0 <= result.evidence[0].strength <= 1.0


def test_volume_runner_excludes_future_candles_at_requested_cutoff():
    from technical_brain.runner import run_analysis

    closes = [100.0 + index * 0.4 for index in range(40)]
    prefix = make_request(closes[:30])
    all_request = make_request(closes)
    with_future = AnalysisRequest(
        prefix.symbol, prefix.timeframe, prefix.as_of_ms, all_request.candles
    )
    engine = VolumeEngine(lookback=5, relative_volume_period=3)

    direct = engine.analyze(with_future)
    assert direct.status == EngineStatus.ERROR
    assert direct.long_strength is None

    baseline = run_analysis(prefix, engines=[engine])
    filtered = run_analysis(with_future, engines=[engine])
    assert "volume" in baseline.valid_engines
    assert "volume" in filtered.valid_engines
    assert filtered.direction == baseline.direction
    assert filtered.score == baseline.score
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in filtered.warnings
