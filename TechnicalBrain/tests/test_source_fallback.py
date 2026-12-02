from types import SimpleNamespace

import pytest

from technical_brain.adapters.fallback import (
    SpotProvider,
    fetch_spot_ohlcv_with_fallback,
)
from technical_brain.contracts import (
    AnalysisRequest,
    Candle,
    Direction,
    EngineResult,
    EngineStatus,
)
from technical_brain.source_runner import run_analysis_from_spot_source


BASE = 1_704_067_200_000
AS_OF = BASE + 180_000


def candles(count=2):
    return tuple(
        Candle(
            BASE + index * 60_000,
            BASE + index * 60_000 + 59_999,
            10.0 + index,
            11.0 + index,
            9.0 + index,
            10.5 + index,
            100.0 + index,
        )
        for index in range(count)
    )


def success(symbol, provider, *, rows=None, as_of=AS_OF, timeframe="1m", volume_unit=None):
    rows = candles() if rows is None else tuple(rows)
    values = dict(
        request=AnalysisRequest(symbol, timeframe, as_of, rows),
        provider=provider,
        market_type="spot",
        symbol=symbol,
        timeframe=timeframe,
        received_rows=len(rows),
        accepted_rows=len(rows),
        pages=1,
        errors=(),
        warnings=(),
    )
    if volume_unit is not None:
        values["volume_unit"] = volume_unit
    return SimpleNamespace(**values)


def provider(name, style, fetcher, *, extra=(), timeframe_map=(), volume_field=None, unit="base"):
    return SpotProvider(
        name=name,
        symbol_style=style,
        fetcher=fetcher,
        extra_kwargs=extra,
        timeframe_map=timeframe_map,
        volume_unit_field=volume_field,
        required_volume_unit=unit,
    )


def test_fallback_tries_next_provider_and_canonicalizes_runner_symbol():
    calls = []

    def unavailable(**kwargs):
        calls.append(("first", kwargs["symbol"]))
        return SimpleNamespace(
            request=None, provider="first", market_type="spot",
            symbol=kwargs["symbol"], timeframe=kwargs["timeframe"],
            received_rows=0, pages=0, errors=("HTTP_503_TEMPORARY",), warnings=(),
        )

    def available(**kwargs):
        calls.append(("second", kwargs["symbol"]))
        return success(kwargs["symbol"], "second")

    result = fetch_spot_ohlcv_with_fallback(
        base_asset="sol", quote_asset="usdt", timeframe="1m",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        providers=(
            provider("first", "concat", unavailable),
            provider("second", "dash", available),
        ),
    )
    assert result.succeeded and result.status == "PASS"
    assert result.source_provider == "second"
    assert result.source_symbol == "SOL-USDT"
    assert result.request.symbol == "SOLUSDT"
    assert calls == [("first", "SOLUSDT"), ("second", "SOL-USDT")]
    assert [item.status for item in result.attempts] == ["FAILED", "PASS"]
    assert result.attempts[1].accepted_rows == 2


def test_gate_quote_volume_is_rejected_before_selecting_next_base_volume_source():
    called = []

    def gate(**kwargs):
        called.append("gate")
        return success(kwargs["symbol"], "gate", volume_unit="quote")

    def bitget(**kwargs):
        called.append("bitget")
        return success(kwargs["symbol"], "bitget")

    result = fetch_spot_ohlcv_with_fallback(
        base_asset="ICP", quote_asset="USDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        providers=(
            provider("gate", "underscore", gate, volume_field="volume_unit"),
            provider("bitget", "concat", bitget),
        ),
    )
    assert result.succeeded and result.source_provider == "bitget"
    assert called == ["gate", "bitget"]
    assert "VOLUME_UNIT_NOT_COMPATIBLE" in result.attempts[0].errors[-1]


def test_gate_base_volume_is_eligible():
    def gate(**kwargs):
        return success(kwargs["symbol"], "gate", volume_unit="base")

    result = fetch_spot_ohlcv_with_fallback(
        base_asset="SOL", quote_asset="USDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        providers=(provider("gate", "underscore", gate, volume_field="volume_unit"),),
    )
    assert result.succeeded and result.source_provider == "gate"


def test_incompatible_quote_asset_never_enters_usdt_fallback_group():
    def must_not_call(**_kwargs):
        raise AssertionError("USD cannot be substituted for USDT")

    result = fetch_spot_ohlcv_with_fallback(
        base_asset="BTC", quote_asset="USD", timeframe="1m",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        providers=(provider("fake", "concat", must_not_call),),
    )
    assert not result.succeeded
    assert result.errors == ("NO_COMPATIBLE_SPOT_PROVIDER_GROUP:USD",)
    assert result.attempts == ()


@pytest.mark.parametrize(
    ("bad_result", "expected"),
    [
        (lambda kwargs: success("WRONGPAIR", "fake"), "ADAPTER_SOURCE_SYMBOL_MISMATCH"),
        (lambda kwargs: success(kwargs["symbol"], "fake", as_of=AS_OF - 1), "ADAPTER_AS_OF_MISMATCH"),
        (lambda kwargs: success(kwargs["symbol"], "fake", timeframe="5m"), "ADAPTER_RESULT_TIMEFRAME_MISMATCH"),
    ],
)
def test_inconsistent_adapter_metadata_is_rejected(bad_result, expected):
    def bad(**kwargs):
        return bad_result(kwargs)

    result = fetch_spot_ohlcv_with_fallback(
        base_asset="SOL", quote_asset="USDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        providers=(provider("fake", "concat", bad),),
    )
    assert not result.succeeded
    assert expected in result.attempts[0].errors


def test_open_candle_after_as_of_is_rejected():
    opened = Candle(BASE, AS_OF + 1, 10.0, 11.0, 9.0, 10.5, 100.0)

    def fake(**kwargs):
        return success(kwargs["symbol"], "fake", rows=(opened,))

    result = fetch_spot_ohlcv_with_fallback(
        base_asset="SOL", quote_asset="USDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        providers=(provider("fake", "concat", fake),),
    )
    assert not result.succeeded
    assert "CANDLE_OUTSIDE_REQUEST_OR_AS_OF_WINDOW" in result.attempts[0].errors


def test_insufficient_rows_trigger_fallback_without_fabricating_data():
    calls = []

    def short(**kwargs):
        calls.append("short")
        return success(kwargs["symbol"], "short", rows=candles(1))

    def enough(**kwargs):
        calls.append("enough")
        return success(kwargs["symbol"], "enough", rows=candles(2))

    result = fetch_spot_ohlcv_with_fallback(
        base_asset="SOL", quote_asset="USDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        min_candles=2,
        providers=(provider("short", "concat", short), provider("enough", "concat", enough)),
    )
    assert result.succeeded and result.source_provider == "enough"
    assert calls == ["short", "enough"]
    assert result.attempts[0].errors == ("INSUFFICIENT_CANDLES:1<2",)


def test_provider_specific_timeframe_mapping_preserves_canonical_timeframe():
    seen = []

    def bybit(**kwargs):
        seen.append(kwargs["timeframe"])
        return success(kwargs["symbol"], "bybit", timeframe="1h")

    result = fetch_spot_ohlcv_with_fallback(
        base_asset="SOL", quote_asset="USDT", timeframe="1h",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        providers=(
            provider("bybit", "concat", bybit, extra=(("category", "spot"),),
                     timeframe_map=(("1h", "60"),)),
        ),
    )
    assert result.succeeded
    assert seen == ["60"]
    assert result.request.timeframe == "1h"


def test_runner_receives_selected_source_and_keeps_provenance():
    def available(**kwargs):
        return success(kwargs["symbol"], "fixture")

    def lightweight_engine(request):
        assert request.symbol == "SOLUSDT"
        return EngineResult(
            engine="fixture_engine",
            version="test",
            status=EngineStatus.VALID,
            long_strength=8.0,
            short_strength=2.0,
        )

    result = run_analysis_from_spot_source(
        base_asset="SOL", quote_asset="USDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        engines=[lightweight_engine],
        providers=(provider("fixture", "concat", available),),
    )
    assert result.source.succeeded
    assert result.source.source_provider == "fixture"
    assert result.analysis is not None
    assert result.analysis.direction == Direction.LONG
    payload = result.to_dict()
    assert payload["source"]["source_provider"] == "fixture"
    assert payload["analysis"]["direction"] == "LONG"


def test_runner_is_not_called_when_all_sources_fail():
    def offline(**kwargs):
        return SimpleNamespace(
            request=None, provider="fixture", market_type="spot",
            symbol=kwargs["symbol"], timeframe=kwargs["timeframe"],
            received_rows=0, pages=0, errors=("FIXTURE_OFFLINE",), warnings=(),
        )

    result = run_analysis_from_spot_source(
        base_asset="ICP", quote_asset="USDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=AS_OF, as_of_ms=AS_OF,
        providers=(provider("fixture", "concat", offline),),
    )
    assert result.analysis is None
    assert not result.source.succeeded
    assert result.source.errors[-1] == "ALL_COMPATIBLE_PROVIDERS_FAILED"
