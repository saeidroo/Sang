from technical_brain.adapters.bybit import (
    BybitProviderError,
    fetch_bybit_ohlcv,
)

BASE = 1_704_067_200_000


def _row(open_ms, *, close="11", volume="100"):
    return [str(open_ms), "10", "12", "9", close, volume, "1000"]


def _response(rows, code=0, message="OK", category="spot", symbol="BTCUSDT"):
    return {"retCode": code, "retMsg": message, "result": {"category": category, "symbol": symbol, "list": rows}}


def test_bybit_maps_descending_spot_rows_to_ascending_standard_candles():
    calls = []

    def transport(url, params, timeout):
        calls.append((url, params, timeout))
        return _response([_row(BASE + 60_000), _row(BASE)])

    result = fetch_bybit_ohlcv(
        symbol="btcusdt", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 120_000, transport=transport,
    )
    assert result.request is not None
    assert result.provider == "bybit"
    assert result.market_type == "spot"
    assert result.symbol == "BTCUSDT"
    assert result.timeframe == "1m"
    assert [c.open_time_ms for c in result.request.candles] == [BASE, BASE + 60_000]
    assert result.request.candles[0].close_time_ms == BASE + 59_999
    assert calls[0][0].endswith("/v5/market/kline")
    assert calls[0][1]["category"] == "spot"


def test_bybit_pagination_moves_backward_from_oldest_open_time():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        if len(calls) == 1:
            return _response([_row(BASE + 120_000), _row(BASE + 60_000)], category="linear")
        return _response([_row(BASE)], category="linear")

    result = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="linear",
        start_time_ms=BASE, end_time_ms=BASE + 180_000,
        as_of_ms=BASE + 180_000, limit=2, transport=transport,
    )
    assert result.request is not None
    assert result.pages == 2
    assert result.accepted_rows == 3
    assert calls[1]["end"] == BASE + 59_999
    assert result.market_type == "linear"


def test_bybit_open_candle_is_removed_by_shared_cutoff():
    result = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 30_000,
        transport=lambda *_: _response([_row(BASE)]),
    )
    assert result.request is None
    assert result.errors == ("NO_ADAPTABLE_ROWS",)


def test_bybit_inverse_category_is_preserved_not_mixed():
    result = fetch_bybit_ohlcv(
        symbol="BTCUSD", timeframe="60", category="inverse",
        start_time_ms=BASE, end_time_ms=BASE + 3_600_000,
        as_of_ms=BASE + 3_600_000,
        transport=lambda *_: _response([_row(BASE)], category="inverse", symbol="BTCUSD"),
    )
    assert result.request is not None
    assert result.market_type == "inverse"
    assert result.timeframe == "1h"


def test_bybit_malformed_rows_are_isolated_and_counted():
    result = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000,
        transport=lambda *_: _response([["bad"], _row(BASE)]),
    )
    assert result.request is not None
    assert result.received_rows == 2
    assert result.accepted_rows == 1
    assert any("BYBIT_ROW_MALFORMED" in item for item in result.warnings)


def test_bybit_nonzero_api_code_is_reported():
    result = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000,
        transport=lambda *_: {"retCode": 10001, "retMsg": "invalid request", "result": {}},
    )
    assert result.request is None
    assert "BYBIT_API_10001" in result.errors[0]


def test_bybit_rate_limit_http_error_is_retried():
    attempts = []
    delays = []

    def transport(*_):
        attempts.append(1)
        if len(attempts) == 1:
            raise BybitProviderError("limited", status_code=429)
        return _response([_row(BASE)])

    result = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, transport=transport,
        sleep=delays.append, backoff_seconds=0.2,
    )
    assert result.request is not None
    assert len(attempts) == 2
    assert delays == [0.2]


def test_bybit_network_failure_retries_are_bounded():
    attempts = []

    def transport(*_):
        attempts.append(1)
        raise BybitProviderError("offline")

    result = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, transport=transport,
        max_retries=1, sleep=lambda _: None,
    )
    assert result.request is None
    assert len(attempts) == 2
    assert "BYBIT_NETWORK_ERROR" in result.errors[0]


def test_bybit_invalid_category_interval_and_monthly_interval_are_rejected():
    common = dict(
        symbol="BTCUSDT", start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, transport=lambda *_: _response([]),
    )
    bad_category = fetch_bybit_ohlcv(timeframe="1", category="option", **common)
    bad_interval = fetch_bybit_ohlcv(timeframe="2", category="spot", **common)
    monthly = fetch_bybit_ohlcv(timeframe="M", category="spot", **common)
    assert bad_category.errors == ("BYBIT_CATEGORY_UNSUPPORTED",)
    assert bad_interval.errors == ("BYBIT_INTERVAL_UNSUPPORTED",)
    assert monthly.errors == ("BYBIT_INTERVAL_UNSUPPORTED",)


def test_bybit_invalid_time_window_and_request_limits_are_rejected():
    common = dict(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, transport=lambda *_: _response([]),
    )
    bad_window = fetch_bybit_ohlcv(**{**common, "end_time_ms": BASE - 1})
    bad_limit = fetch_bybit_ohlcv(**{**common, "limit": 1001})
    assert bad_window.errors == ("TIME_WINDOW_INVALID",)
    assert bad_limit.errors == ("REQUEST_LIMITS_INVALID",)


def test_bybit_timeout_parameter_rejects_non_finite_values():
    import math

    result = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, timeout=math.inf,
        transport=lambda *_: _response([]),
    )
    assert result.errors == ("REQUEST_LIMITS_INVALID",)


def test_bybit_real_transport_timeout_is_reported():
    import technical_brain.adapters.bybit as adapter

    def timeout(*_args, **_kwargs):
        raise TimeoutError("timed out")

    original = adapter.urlopen
    adapter.urlopen = timeout
    try:
        result = fetch_bybit_ohlcv(
            symbol="BTCUSDT", timeframe="1", category="spot",
            start_time_ms=BASE, end_time_ms=BASE + 60_000,
            as_of_ms=BASE + 60_000, max_retries=0,
        )
    finally:
        adapter.urlopen = original
    assert result.request is None
    assert "BYBIT_NETWORK_ERROR:TimeoutError" in result.errors[0]



def test_bybit_api_rate_limit_code_uses_bounded_retry():
    calls = []
    delays = []

    def transport(*_):
        calls.append(1)
        if len(calls) == 1:
            return _response([], code=10006, message="rate limit")
        return _response([_row(BASE)])

    result = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, transport=transport,
        sleep=delays.append, backoff_seconds=0.3,
    )
    assert result.request is not None
    assert len(calls) == 2
    assert delays == [0.3]


def test_bybit_response_category_or_symbol_mismatch_is_rejected():
    wrong_symbol = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000,
        transport=lambda *_: _response([_row(BASE)], symbol="ETHUSDT"),
    )
    wrong_category = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="linear",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000,
        transport=lambda *_: _response([_row(BASE)], category="spot"),
    )
    assert wrong_symbol.errors == ("BYBIT_RESPONSE_SYMBOL_MISMATCH",)
    assert wrong_category.errors == ("BYBIT_RESPONSE_CATEGORY_MISMATCH",)


def test_bybit_fractional_open_timestamp_is_not_truncated():
    result = fetch_bybit_ohlcv(
        symbol="BTCUSDT", timeframe="1", category="spot",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000,
        transport=lambda *_: _response([["1704067200000.5", "10", "12", "9", "11", "100"]]),
    )
    assert result.request is None
    assert result.errors == ("BYBIT_PAGE_HAS_NO_VALID_OPEN_TIMES",)
