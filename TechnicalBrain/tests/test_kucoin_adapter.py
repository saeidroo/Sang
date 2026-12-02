from technical_brain.adapters.kucoin import KuCoinProviderError, fetch_kucoin_spot_ohlcv

BASE = 1_704_067_200_000


def row(ts_ms, *, opened="10", closed="11", high="12", low="9", volume="100"):
    # KuCoin classic Spot schema: [time(s), open, close, high, low, volume, turnover]
    return [str(ts_ms // 1000), opened, closed, high, low, volume, "1100"]


def payload(rows):
    return {"code": "200000", "data": rows}


def call(**kw):
    args = dict(
        symbol="BTC-USDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 120_000,
        transport=lambda *_: payload([row(BASE + 60_000), row(BASE)]),
    )
    args.update(kw)
    return fetch_kucoin_spot_ohlcv(**args)


def test_kucoin_maps_classic_spot_schema_and_normalizes_symbol():
    calls = []
    result = fetch_kucoin_spot_ohlcv(
        symbol="btc-usdt", timeframe="1m", start_time_ms=BASE,
        end_time_ms=BASE + 120_000, as_of_ms=BASE + 120_000,
        transport=lambda url, params, timeout: (
            calls.append((url, dict(params), timeout))
            or payload([row(BASE + 60_000), row(BASE)])
        ),
    )
    assert result.request is not None
    assert result.provider == "kucoin" and result.market_type == "spot"
    assert result.symbol == "BTC-USDT"
    assert [c.open_time_ms for c in result.request.candles] == [BASE, BASE + 60_000]
    first = result.request.candles[0]
    assert (first.open, first.close, first.high, first.low, first.volume) == (10, 11, 12, 9, 100)
    assert first.close_time_ms == BASE + 59_999
    assert calls[0][0].endswith("/api/v1/market/candles")
    assert calls[0][1] == {
        "symbol": "BTC-USDT", "type": "1min",
        "startAt": BASE // 1000, "endAt": (BASE + 120_000) // 1000,
    }


def test_kucoin_paginates_backwards_using_oldest_timestamp_minus_one_second():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        if len(calls) == 1:
            return payload([row(BASE + 60_000), row(BASE)])
        return payload([row(BASE - 60_000)])

    result = call(
        start_time_ms=BASE - 60_000, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 120_000, limit=2, transport=transport,
    )
    assert result.request is not None and result.pages == 2
    assert result.received_rows == result.accepted_rows == 3
    assert calls[1]["endAt"] == BASE // 1000 - 1


def test_kucoin_excludes_open_and_future_candles_at_as_of_cutoff():
    result = call(as_of_ms=BASE + 30_000, transport=lambda *_: payload([row(BASE)]))
    assert result.request is None
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors


def test_kucoin_isolates_malformed_rows_and_keeps_valid_rows():
    result = call(transport=lambda *_: payload([["bad"], row(BASE)]))
    assert result.request is not None
    assert result.received_rows == 2 and result.accepted_rows == 1
    assert any("KUCOIN_ROW_MALFORMED" in item for item in result.warnings)


def test_kucoin_rejects_invalid_response_envelope():
    result = call(transport=lambda *_: {"code": "400100", "msg": "invalid"})
    assert result.request is None
    assert result.errors == ("KUCOIN_RESPONSE_ENVELOPE_INVALID",)


def test_kucoin_rejects_non_list_data():
    result = call(transport=lambda *_: {"code": "200000", "data": {}})
    assert result.request is None
    assert result.errors == ("KUCOIN_RESPONSE_DATA_INVALID",)


def test_kucoin_retries_http_429_using_retry_after():
    calls, delays = [], []

    def transport(*_):
        calls.append(1)
        if len(calls) == 1:
            raise KuCoinProviderError("limited", status_code=429, retry_after="1.25")
        return payload([row(BASE)])

    result = call(transport=transport, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [1.25]


def test_kucoin_retries_api_rate_limit_code_with_bounded_backoff():
    calls, delays = [], []

    def transport(*_):
        calls.append(1)
        if len(calls) == 1:
            return {"code": "429000", "msg": "Too Many Requests"}
        return payload([row(BASE)])

    result = call(transport=transport, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [0.5]


def test_kucoin_server_errors_retry_but_client_errors_do_not():
    calls = []

    def transient(*_):
        calls.append(1)
        if len(calls) == 1:
            raise KuCoinProviderError("server", status_code=503)
        return payload([row(BASE)])

    result = call(transport=transient, sleep=lambda _: None)
    assert result.request is not None and len(calls) == 2

    calls.clear()

    def client_error(*_):
        calls.append(1)
        raise KuCoinProviderError("bad request", status_code=400)

    result = call(transport=client_error, sleep=lambda _: None)
    assert result.request is None and len(calls) == 1


def test_kucoin_network_retries_are_bounded():
    calls = []

    def offline(*_):
        calls.append(1)
        raise KuCoinProviderError("offline")

    result = call(transport=offline, max_retries=1, sleep=lambda _: None)
    assert result.request is None and len(calls) == 2
    assert result.errors == ("offline",)


def test_kucoin_empty_candle_data_is_reported_without_fabricating_rows():
    result = call(transport=lambda *_: payload([]))
    assert result.request is None
    assert result.errors == ("NO_ADAPTABLE_ROWS",)


def test_kucoin_rejects_unsupported_and_calendar_month_intervals():
    assert call(timeframe="2m").errors == ("KUCOIN_INTERVAL_UNSUPPORTED",)
    assert call(timeframe="1M").errors == ("KUCOIN_INTERVAL_UNSUPPORTED",)


def test_kucoin_rejects_invalid_symbol_market_window_and_limits():
    assert call(symbol="BTCUSDT").errors == ("KUCOIN_SYMBOL_FORMAT_INVALID",)
    assert call(end_time_ms=BASE - 1).errors == ("TIME_WINDOW_INVALID",)
    assert call(limit=1501).errors == ("REQUEST_LIMITS_INVALID",)


def test_kucoin_rejects_non_finite_timeout():
    import math
    assert call(timeout=math.inf).errors == ("REQUEST_LIMITS_INVALID",)


def test_kucoin_cursor_stall_is_detected():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        return payload([row(BASE + 60_000), row(BASE)])

    result = call(start_time_ms=BASE - 60_000, limit=2, transport=transport)
    assert result.request is None
    assert result.errors == ("KUCOIN_PAGINATION_CURSOR_DID_NOT_ADVANCE",)
    assert len(calls) == 2
