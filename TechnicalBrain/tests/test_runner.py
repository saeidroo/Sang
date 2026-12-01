from technical_brain.contracts import (
    AnalysisRequest, Candle, Direction, EngineResult, EngineStatus,
)
from technical_brain.runner import run_analysis


def test_empty_input_is_rejected_but_does_not_fake_a_score():
    request = AnalysisRequest("SOLUSDT", "1h", 1000, ())
    result = run_analysis(request)
    assert result.direction == Direction.UNAVAILABLE
    assert result.score is None
    assert "INSUFFICIENT_CANDLES" in result.errors["input_validation"]


def test_single_valid_candle_reaches_engines_without_global_block():
    request = AnalysisRequest(
        "SOLUSDT", "1h", 2000,
        (Candle(0, 999, 10, 11, 9, 10.5, 100),),
    )

    def lightweight_engine(_request):
        return EngineResult(
            engine="lightweight",
            version="test",
            status=EngineStatus.VALID,
            long_strength=7.0,
            short_strength=3.0,
        )

    result = run_analysis(request, [lightweight_engine])
    assert result.direction == Direction.LONG
    assert result.valid_engines == ("lightweight",)
    assert result.score == 7.0


def test_empty_engine_registry_does_not_create_a_fake_neutral_score():
    request = AnalysisRequest(
        "SOLUSDT", "1h", 2000,
        (
            Candle(0, 999, 10, 11, 9, 10.5, 100),
            Candle(1000, 1999, 10.5, 12, 10, 11, 120),
        ),
    )
    result = run_analysis(request)
    assert result.direction == Direction.UNAVAILABLE
    assert result.score is None


def test_input_gap_warnings_reach_brain_result():
    request = AnalysisRequest(
        "SOLUSDT", "1m", 180000,
        (
            Candle(0, 59999, 10, 12, 9, 11, 100),
            Candle(120000, 179999, 11, 13, 10, 12, 120),
        ),
    )
    result = run_analysis(request)
    assert "CANDLE_1_GAP_DETECTED:1" in result.warnings
