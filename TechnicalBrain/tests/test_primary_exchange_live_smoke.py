from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys


_SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "primary_exchange_live_smoke.py"
)
_SPEC = spec_from_file_location("technical_brain_primary_smoke", _SCRIPT_PATH)
if _SPEC is None or _SPEC.loader is None:
    raise ImportError(f"Unable to load primary smoke script from {_SCRIPT_PATH}")
_SMOKE_MODULE = module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _SMOKE_MODULE
_SPEC.loader.exec_module(_SMOKE_MODULE)

_run_bingx_diagnostics = _SMOKE_MODULE._run_bingx_diagnostics
_run_bingx_adapter_history_probe = _SMOKE_MODULE._run_bingx_adapter_history_probe
_summarize_bingx_diagnostic_response = (
    _SMOKE_MODULE._summarize_bingx_diagnostic_response
)


def _candle(open_time):
    return [open_time, "100", "102", "99", "101", "12", open_time + 59_999, "1212"]


def test_bingx_diagnostics_distinguish_symbol_history_and_current_kline_routes():
    now_ms = 1_704_067_200_000 + 20 * 60_000
    calls = []
    sleeps = []

    def get_json(path, params):
        calls.append((path, dict(params)))
        if path.endswith("/common/symbols"):
            return {
                "code": 0,
                "data": {"symbols": [{"symbol": "BTC-USDT", "status": 1}]},
            }
        if path.endswith("/his/v1/kline") and "startTime" not in params:
            return {"code": 0, "data": [_candle(now_ms - 60_000)]}
        if path.endswith("/his/v1/kline"):
            start = params.get("startTime")
            if start == now_ms - 60_000:
                return {"code": 0, "data": [_candle(now_ms - 60_000)]}
            if start is not None and start < now_ms - 86_400_000:
                return {
                    "code": 0,
                    "data": [_candle(start + index * 60_000) for index in range(5)],
                }
            return {"code": 100204, "msg": "no data found", "data": []}
        if path.endswith("/spot/v2/market/kline"):
            start = params["startTime"]
            return {
                "code": 0,
                "data": [_candle(start + index * 60_000) for index in range(5)],
            }
        raise AssertionError(f"Unexpected BingX route: {path}")

    result = _run_bingx_diagnostics(
        now_ms, get_json=get_json, sleep=sleeps.append
    )
    by_name = {item["probe"]: item for item in result["probes"]}

    assert by_name["symbol_listing"]["status"] == "MATCH"
    assert by_name["symbol_listing"]["matches"] == [
        {"symbol": "BTC-USDT", "status": 1}
    ]
    assert by_name["historical_latest"]["status"] == "DATA"
    assert by_name["historical_window_5m"]["status"] == "API_ERROR"
    assert by_name["historical_window_5m"]["api_code"] == "100204"
    assert by_name["historical_window_from_latest_response"]["status"] == "DATA"
    assert by_name["historical_window_24h_ago"]["status"] == "DATA"
    assert by_name["historical_window_2d_ago"]["status"] == "DATA"
    assert by_name["historical_window_7d_ago"]["status"] == "DATA"
    assert by_name["historical_window_30d_ago"]["status"] == "DATA"
    assert by_name["historical_window_365d_ago"]["status"] == "DATA"
    assert by_name["current_spot_kline_window_5m"]["status"] == "DATA"
    assert by_name["current_spot_kline_window_24h_ago"]["status"] == "DATA"
    assert by_name["current_spot_kline_window_2d_ago"]["status"] == "DATA"
    assert by_name["current_spot_kline_window_30d_ago"]["status"] == "DATA"
    assert by_name["current_spot_kline_window_365d_ago"]["status"] == "DATA"
    assert result["credentials_used"] is False
    assert result["trading_actions"] == 0
    assert result["window_end_ms"] - result["window_start_ms"] == 4 * 60_000
    assert len(calls) == 14
    assert len(sleeps) == 14 and all(delay == 1.05 for delay in sleeps)


def test_bingx_diagnostic_reports_missing_symbol_and_malformed_payload():
    missing = _summarize_bingx_diagnostic_response(
        "symbol_listing", {"code": 0, "data": {"symbols": []}}
    )
    assert missing == {
        "probe": "symbol_listing", "status": "NOT_LISTED", "matches": []
    }

    malformed = _summarize_bingx_diagnostic_response(
        "historical_latest", {"code": 0, "data": {"unexpected": []}}
    )
    assert malformed == {
        "probe": "historical_latest", "status": "RESPONSE_SHAPE_INVALID"
    }

    api_error = _summarize_bingx_diagnostic_response(
        "historical_latest",
        {"code": 100204, "msg": "no data found", "data": []},
    )
    assert api_error["status"] == "API_ERROR"
    assert api_error["api_code"] == "100204"



def test_bingx_adapter_history_probe_uses_exact_30_day_closed_window():
    from types import SimpleNamespace

    now_ms = 1_704_067_200_000 + 20 * 60_000
    seen = []

    def fake_fetcher(**kwargs):
        seen.append(kwargs)
        candles = tuple(
            SimpleNamespace(open_time_ms=kwargs["start_time_ms"] + index * 60_000)
            for index in range(5)
        )
        return SimpleNamespace(
            request=SimpleNamespace(
                symbol=kwargs["symbol"],
                timeframe=kwargs["timeframe"],
                candles=candles,
            ),
            provider="bingx",
            market_type="spot",
            symbol="BTC-USDT",
            timeframe="1m",
            pages=1,
            source_endpoints=("/openApi/market/his/v1/kline",),
            warnings=("BINGX_SPOT_V2_KLINE_100204_FALLBACK_TO_HISTORICAL_KLINE",),
            errors=(),
        )

    result = _run_bingx_adapter_history_probe(now_ms, fetcher=fake_fetcher)

    assert result["status"] == "PASS"
    assert result["accepted_candles"] == 5
    assert result["source_endpoints"] == ["/openApi/market/his/v1/kline"]
    assert seen[0]["symbol"] == "BTC-USDT"
    assert seen[0]["timeframe"] == "1m"
    assert seen[0]["end_time_ms"] - seen[0]["start_time_ms"] == 4 * 60_000
    assert seen[0]["as_of_ms"] == now_ms
    assert seen[0]["max_pages"] == 4
    assert seen[0]["max_retries"] == 1
    assert result["credentials_used"] is False
    assert result["trading_actions"] == 0


def test_bingx_adapter_history_probe_fails_closed_without_valid_request():
    from types import SimpleNamespace

    result = _run_bingx_adapter_history_probe(
        1_704_067_200_000,
        fetcher=lambda **_: SimpleNamespace(
            request=None,
            provider="bingx",
            market_type="spot",
            symbol="BTC-USDT",
            timeframe="1m",
            pages=0,
            source_endpoints=(),
            warnings=(),
            errors=("BINGX_API_ERROR:100204:no data found",),
        ),
    )
    assert result["status"] == "FAILED"
    assert result["accepted_candles"] == 0
    assert result["errors"] == ["BINGX_API_ERROR:100204:no data found"]
