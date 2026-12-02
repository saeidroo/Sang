from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.engines.ichimoku import IchimokuEngine


def make_request(closes, *, highs=None, lows=None):
    highs = highs or [value + 1.0 for value in closes]
    lows = lows or [value - 1.0 for value in closes]
    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=closes[i],
            high=highs[i],
            low=lows[i],
            close=closes[i],
            volume=100.0,
        )
        for i in range(len(closes))
    )
    return AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, candles)


def test_ichimoku_produces_partial_evidence_before_cloud_warmup():
    result = IchimokuEngine(tenkan_period=3, kijun_period=5, senkou_b_period=8, displacement=4).analyze(
        make_request([100 + i for i in range(7)])
    )
    assert result.status == EngineStatus.VALID
    assert "tenkan_kijun" in result.available_components
    assert result.visible_span_b is None
    assert "ICHIMOKU_CLOUD_WARMUP_INCOMPLETE" in result.warnings
    assert "chikou" in result.available_components
    assert "ICHIMOKU_PARTIAL_COMPONENTS:2/4" in result.warnings


def test_ichimoku_full_bullish_structure_votes_long():
    result = IchimokuEngine(3, 5, 8, 4).analyze(
        make_request([100 + i * 2 for i in range(30)])
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    assert result.long_strength > result.short_strength
    assert len(result.available_components) == 4


def test_ichimoku_full_bearish_structure_votes_short():
    result = IchimokuEngine(3, 5, 8, 4).analyze(
        make_request([160 - i * 2 for i in range(30)])
    )
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.SHORT
    assert result.short_strength > result.long_strength


def test_ichimoku_flat_market_is_neutral():
    result = IchimokuEngine(3, 5, 8, 4).analyze(make_request([100.0] * 30))
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.NEUTRAL
    assert result.long_strength == result.short_strength == 5.0


def test_ichimoku_abstains_if_no_component_can_be_computed():
    result = IchimokuEngine(9, 26, 52, 26).analyze(make_request([100, 101, 102, 103]))
    assert result.status == EngineStatus.ABSTAIN
    assert result.long_strength is None


def test_ichimoku_callable_is_runner_compatible():
    request = make_request([100 + i for i in range(30)])
    result = IchimokuEngine(3, 5, 8, 4)(request)
    assert result.engine == "ichimoku"
    assert result.status == EngineStatus.VALID
    assert result.long_strength is not None

def test_ichimoku_score_is_bounded_complementary_and_evidence_consistent():
    engine = IchimokuEngine(3, 5, 8, 4)
    for closes in (
        [100.0 + index * 2 for index in range(30)],
        [160.0 - index * 2 for index in range(30)],
        [100.0] * 30,
    ):
        result = engine.analyze(make_request(closes))
        assert result.status == EngineStatus.VALID
        assert 0.0 <= result.long_strength <= 10.0
        assert 0.0 <= result.short_strength <= 10.0
        assert result.long_strength + result.short_strength == 10.0
        assert all(0.0 <= item.strength <= 1.0 for item in result.evidence)
        assert all(item.group == "ichimoku" for item in result.evidence)


def test_ichimoku_is_invariant_to_positive_price_scale():
    closes = [100.0 + index * 1.5 for index in range(35)]
    engine = IchimokuEngine(3, 5, 8, 4)
    baseline = engine.analyze(make_request(closes))
    scaled = engine.analyze(make_request([value * 1000.0 for value in closes]))

    assert baseline.status == scaled.status == EngineStatus.VALID
    assert baseline.direction == scaled.direction
    assert scaled.long_strength == baseline.long_strength
    assert scaled.short_strength == baseline.short_strength
    assert scaled.tenkan == baseline.tenkan * 1000.0
    assert scaled.kijun == baseline.kijun * 1000.0


def test_ichimoku_runner_excludes_future_candles_without_changing_cutoff_result():
    from technical_brain.runner import run_analysis

    closes = [100.0 + index * 1.25 for index in range(35)]
    prefix = make_request(closes[:25])
    all_candles = make_request(closes).candles
    with_future = AnalysisRequest(
        prefix.symbol, prefix.timeframe, prefix.as_of_ms, all_candles
    )
    engine = IchimokuEngine(3, 5, 8, 4)

    direct = engine.analyze(with_future)
    assert direct.status == EngineStatus.ERROR
    assert direct.long_strength is None

    baseline = run_analysis(prefix, engines=[engine])
    filtered = run_analysis(with_future, engines=[engine])
    assert "ichimoku" in baseline.valid_engines
    assert "ichimoku" in filtered.valid_engines
    assert filtered.direction == baseline.direction
    assert filtered.score == baseline.score
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in filtered.warnings
