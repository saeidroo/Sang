from technical_brain.contracts import AnalysisRequest, Candle, Direction, EngineStatus
from technical_brain.mtf import MultiTimeframeEngine


def make_request(symbol, timeframe, count, duration_ms, step=0.2, start=100.0):
    candles = tuple(
        Candle(
            open_time_ms=i * duration_ms,
            close_time_ms=(i + 1) * duration_ms - 1,
            open=start + i * step,
            high=start + i * step + 1.0,
            low=start + i * step - 1.0,
            close=start + i * step,
            volume=100.0 + i,
        )
        for i in range(count)
    )
    return AnalysisRequest(symbol, timeframe, candles[-1].close_time_ms, candles)


def test_mtf_uses_only_higher_timeframe_candles_closed_by_base_asof():
    base = make_request("SOLUSDT", "1h", 140, 3_600_000)
    higher = make_request("SOLUSDT", "4h", 60, 14_400_000, step=0.8)
    result = MultiTimeframeEngine().analyze(base, [higher])
    assert result.status == EngineStatus.VALID
    assert result.direction == Direction.LONG
    higher_snapshot = next(item for item in result.snapshots if item.timeframe == "4h")
    assert len(higher_snapshot.request.candles) == 35
    assert higher_snapshot.request.candles[-1].close_time_ms == base.as_of_ms
    assert "MTF_FUTURE_OR_OPEN_CANDLES_EXCLUDED:4h:25" in result.warnings


def test_mtf_skips_same_or_lower_timeframe():
    base = make_request("SOLUSDT", "1h", 140, 3_600_000)
    lower = make_request("SOLUSDT", "15m", 200, 900_000)
    result = MultiTimeframeEngine().analyze(base, [lower])
    assert result.status == EngineStatus.ABSTAIN
    assert "MTF_NOT_HIGHER_TIMEFRAME_SKIPPED:15m" in result.warnings


def test_mtf_skips_symbol_mismatch_without_poisoning_base_snapshot():
    base = make_request("SOLUSDT", "1h", 140, 3_600_000)
    other = make_request("ICPUSDT", "4h", 60, 14_400_000)
    result = MultiTimeframeEngine().analyze(base, [other])
    assert result.status == EngineStatus.ABSTAIN
    assert "MTF_SYMBOL_MISMATCH_SKIPPED:4h" in result.warnings


def test_mtf_reports_engine_result_contract():
    base = make_request("SOLUSDT", "1h", 140, 3_600_000)
    higher = make_request("SOLUSDT", "4h", 60, 14_400_000, step=0.8)
    result = MultiTimeframeEngine().analyze(base, [higher]).to_engine_result()
    assert result.engine == "multi_timeframe"
    assert result.status == EngineStatus.VALID
    assert result.long_strength is not None
    assert result.short_strength is not None


def test_mtf_abstains_when_no_higher_timeframe_is_supplied():
    base = make_request("SOLUSDT", "1h", 140, 3_600_000)
    result = MultiTimeframeEngine().analyze(base, [])
    assert result.status == EngineStatus.ABSTAIN
    assert result.abstain_reason == "INSUFFICIENT_VALID_TIMEFRAME_VOTES"
