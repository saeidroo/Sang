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
