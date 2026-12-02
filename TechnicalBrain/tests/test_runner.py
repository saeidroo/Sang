from technical_brain.contracts import (
    AnalysisRequest, Candle, Direction, EngineResult, EngineStatus,
)
from technical_brain.runner import run_analysis


def test_empty_input_is_rejected_but_does_not_fake_a_score():
    request = AnalysisRequest("SOLUSDT", "1h", 1000, ())
    result = run_analysis(request)
    assert result.direction == Direction.UNAVAILABLE
    assert result.score is None
    assert "NO_CANDLES" in result.errors["input_validation"]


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


def test_explicit_empty_engine_registry_does_not_create_a_fake_neutral_score():
    request = AnalysisRequest(
        "SOLUSDT", "1h", 2000,
        (
            Candle(0, 999, 10, 11, 9, 10.5, 100),
            Candle(1000, 1999, 10.5, 12, 10, 11, 120),
        ),
    )
    result = run_analysis(request, engines=[])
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


def test_default_runner_executes_independent_engine_registry():
    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=100.0 + i * 0.2,
            high=101.0 + i * 0.2,
            low=99.0 + i * 0.2,
            close=100.0 + i * 0.2,
            volume=100.0 + i,
        )
        for i in range(120)
    )
    request = AnalysisRequest("SOLUSDT", "1m", candles[-1].close_time_ms, candles)
    result = run_analysis(request)
    assert "trend" in result.valid_engines
    assert "momentum" in result.valid_engines
    assert "ichimoku" in result.valid_engines
    assert result.direction == Direction.LONG
    assert result.score is not None
    # The default registry has 11 engines: every one must return exactly one
    # terminal state and no engine exception may disappear from the report.
    assert len(result.valid_engines) + len(result.abstentions) + len(result.errors) == 11
    assert result.errors == {}
    assert 1.0 <= result.score <= 10.0
    assert result.long_score > result.short_score


def test_future_candles_cannot_change_a_historical_as_of_result():
    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=100.0 + i * 0.1,
            high=101.0 + i * 0.1,
            low=99.0 + i * 0.1,
            close=100.0 + i * 0.1,
            volume=100.0 + i,
        )
        for i in range(120)
    )
    cutoff_index = 79
    as_of_ms = candles[cutoff_index].close_time_ms
    historical = AnalysisRequest("TESTUSDT", "1m", as_of_ms, candles[:cutoff_index + 1])
    contaminated = AnalysisRequest("TESTUSDT", "1m", as_of_ms, candles)
    expected = run_analysis(historical)
    actual = run_analysis(contaminated)
    assert actual.direction == expected.direction
    assert actual.score == expected.score
    assert actual.long_score == expected.long_score
    assert actual.short_score == expected.short_score
    assert actual.coverage == expected.coverage
    assert actual.valid_engines == expected.valid_engines
    assert actual.abstentions == expected.abstentions
    assert actual.errors == expected.errors
    assert actual.evidence == expected.evidence

def test_engine_exception_is_isolated_and_other_engine_still_contributes():
    request = AnalysisRequest(
        "SOLUSDT", "1h", 2000,
        (Candle(0, 999, 10, 11, 9, 10.5, 100),),
    )

    def broken_engine(_request):
        raise RuntimeError("synthetic failure")

    def healthy_engine(_request):
        return EngineResult(
            engine="healthy",
            version="test",
            status=EngineStatus.VALID,
            long_strength=8.0,
            short_strength=2.0,
        )

    result = run_analysis(request, [broken_engine, healthy_engine])

    assert result.direction == Direction.LONG
    assert result.score == 8.0
    assert result.valid_engines == ("healthy",)
    assert result.errors == {"broken_engine": "ENGINE_ERROR"}
    assert "ENGINE_EXCEPTION:RuntimeError" in result.warnings


def test_engine_returning_wrong_type_is_reported_without_stopping_pipeline():
    request = AnalysisRequest(
        "SOLUSDT", "1h", 2000,
        (Candle(0, 999, 10, 11, 9, 10.5, 100),),
    )

    def malformed_engine(_request):
        return {"direction": "LONG", "score": 10}

    def healthy_engine(_request):
        return EngineResult(
            engine="healthy",
            version="test",
            status=EngineStatus.VALID,
            long_strength=7.0,
            short_strength=3.0,
        )

    result = run_analysis(request, [malformed_engine, healthy_engine])

    assert result.direction == Direction.LONG
    assert result.score == 7.0
    assert result.errors == {"malformed_engine": "ENGINE_ERROR"}
    assert "ENGINE_EXCEPTION:TypeError" in result.warnings

def test_default_brain_result_is_json_serializable_with_stable_output_fields():
    import json

    candles = tuple(
        Candle(
            open_time_ms=i * 60_000,
            close_time_ms=(i + 1) * 60_000 - 1,
            open=100.0 + i * 0.3,
            high=101.0 + i * 0.3,
            low=99.0 + i * 0.3,
            close=100.0 + i * 0.3,
            volume=100.0 + i,
        )
        for i in range(120)
    )
    request = AnalysisRequest("TESTUSDT", "1m", candles[-1].close_time_ms, candles)
    result = run_analysis(request)

    payload = result.to_dict()
    encoded = json.dumps(payload, allow_nan=False)

    assert encoded
    assert payload["direction"] in {"LONG", "SHORT", "NEUTRAL", "UNAVAILABLE"}
    assert isinstance(payload["evidence"], list)
    assert set(payload["signal_confirmation"]) == {
        "confirmed", "direction", "mark", "color", "label"
    }

def test_cli_reads_historical_json_and_prints_machine_readable_result(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from technical_brain.cli import main

    candles = [
        {
            "open_time_ms": index * 60_000,
            "close_time_ms": (index + 1) * 60_000 - 1,
            "open": 100.0 + index * 0.2,
            "high": 101.0 + index * 0.2,
            "low": 99.0 + index * 0.2,
            "close": 100.0 + index * 0.2,
            "volume": 100.0 + index,
        }
        for index in range(120)
    ]
    input_path = tmp_path / "historical.json"
    input_path.write_text(
        json.dumps({
            "symbol": "TESTUSDT",
            "timeframe": "1m",
            "as_of_ms": candles[-1]["close_time_ms"],
            "candles": candles,
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["technical-brain", "--input", str(input_path)])

    exit_code = main()
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert payload["symbol"] == "TESTUSDT"
    assert payload["direction"] in {"LONG", "SHORT", "NEUTRAL", "UNAVAILABLE"}
    assert "signal_confirmation" in payload
