from technical_brain.adapters.bitget import BitgetProviderError, fetch_bitget_spot_history_ohlcv

BASE = 1_704_067_200_000


def row(ts_ms, *, opened="10", high="12", low="9", closed="11",
        base_volume="100", quote_volume="1100"):
    return [str(ts_ms), opened, high, low, closed, base_volume, quote_volume]


def envelope(rows, code="00000"):
    return {"code": code, "msg": "success", "requestTime": BASE, "data": rows}


def call(**kw):
    args = dict(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 180_000,
        transport=lambda *_: envelope([row(BASE), row(BASE + 60_000)]),
    )
    args.update(kw)
    return fetch_bitget_spot_history_ohlcv(**args)


def test_bitget_maps_spot_history_schema_and_base_volume():
    calls = []
    result = fetch_bitget_spot_history_ohlcv(
        symbol="btcusdt", timeframe="1m", start_time_ms=BASE,
        end_time_ms=BASE + 120_000, as_of_ms=BASE + 180_000,
        transport=lambda url, params, timeout: (
            calls.append((url, dict(params), timeout))
            or envelope([row(BASE), row(BASE + 60_000)])
        ),
    )
    assert result.request is not None
    assert result.provider == "bitget" and result.market_type == "spot"
    assert result.symbol == "BTCUSDT"
    first, second = result.request.candles
    assert (first.open, first.high, first.low, first.close, first.volume) == (10, 12, 9, 11, 100)
    assert first.close_time_ms == BASE + 59_999
    assert second.open_time_ms == BASE + 60_000
    assert calls[0][0].endswith("/api/v3/market/history-candles")
    assert calls[0][1] == {
        "category": "SPOT", "symbol": "BTCUSDT", "interval": "1m",
        "type": "market", "startTime": str(BASE - 1),
        "endTime": str(BASE + 120_001), "limit": "100",
    }


def test_bitget_uses_official_uppercase_hour_interval_mapping():
    calls = []
    result = call(timeframe="4h", as_of_ms=BASE + 14_400_000, transport=lambda url, params, timeout: (
        calls.append(dict(params)) or envelope([row(BASE)])
    ))
    assert result.request is not None
    assert calls[0]["interval"] == "4H"


def test_bitget_paginates_with_exclusive_time_bounds_without_duplicate_rows():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        if len(calls) == 1:
            return envelope([row(BASE), row(BASE + 60_000)])
        return envelope([row(BASE + 120_000)])

    result = call(limit=2, transport=transport)
    assert result.request is not None and result.pages == 2
    assert result.received_rows == result.accepted_rows == 3
    assert [c.open_time_ms for c in result.request.candles] == [
        BASE, BASE + 60_000, BASE + 120_000
    ]
    assert int(calls[0]["endTime"]) == BASE + 120_000
    assert int(calls[1]["startTime"]) == BASE + 120_000 - 1


def test_bitget_limit_one_still_advances_by_one_full_candle():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        stamp = BASE + (len(calls) - 1) * 60_000
        return envelope([row(stamp)])

    result = call(limit=1, transport=transport)
    assert result.request is not None and result.pages == 3
    assert [c.open_time_ms for c in result.request.candles] == [
        BASE, BASE + 60_000, BASE + 120_000
    ]


def test_bitget_filters_extra_rows_outside_requested_page_window():
    result = call(transport=lambda *_: envelope([
        row(BASE - 60_000), row(BASE), row(BASE + 60_000)
    ]))
    assert result.request is not None
    assert [c.open_time_ms for c in result.request.candles] == [BASE, BASE + 60_000]
    assert any("BITGET_ROW_OUTSIDE_PAGE_WINDOW" in item for item in result.warnings)


def test_bitget_cutoff_excludes_open_and_future_candles():
    result = call(as_of_ms=BASE + 30_000, transport=lambda *_: envelope([row(BASE)]))
    assert result.request is None
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors


def test_bitget_isolates_malformed_rows_and_keeps_valid_rows():
    result = call(transport=lambda *_: envelope([["bad"], row(BASE)]))
    assert result.request is not None
    assert result.received_rows == 2 and result.accepted_rows == 1
    assert any("BITGET_ROW_MALFORMED" in item for item in result.warnings)


def test_bitget_rejects_invalid_response_code_and_data_shape():
    assert call(transport=lambda *_: envelope([], code="40001")).errors == (
        "BITGET_RESPONSE_ENVELOPE_INVALID",
    )
    assert call(transport=lambda *_: {"code": "00000", "data": {}}).errors == (
        "BITGET_RESPONSE_DATA_INVALID",
    )


def test_bitget_retries_http_429_using_retry_after():
    calls, delays = [], []

    def transport(*_):
        calls.append(1)
        if len(calls) == 1:
            raise BitgetProviderError("limited", status_code=429, retry_after="1.2")
        return envelope([row(BASE)])

    result = call(transport=transport, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [1.2]


def test_bitget_retries_server_errors_but_not_client_errors():
    calls = []

    def transient(*_):
        calls.append(1)
        if len(calls) == 1:
            raise BitgetProviderError("server", status_code=503)
        return envelope([row(BASE)])

    result = call(transport=transient, sleep=lambda _: None)
    assert result.request is not None and len(calls) == 2

    calls.clear()

    def client_error(*_):
        calls.append(1)
        raise BitgetProviderError("bad request", status_code=400)

    result = call(transport=client_error, sleep=lambda _: None)
    assert result.request is None and len(calls) == 1


def test_bitget_network_retries_are_bounded():
    calls = []

    def offline(*_):
        calls.append(1)
        raise BitgetProviderError("offline")

    result = call(transport=offline, max_retries=1, sleep=lambda _: None)
    assert result.request is None and len(calls) == 2
    assert result.errors == ("offline",)


def test_bitget_empty_history_is_not_fabricated():
    result = call(transport=lambda *_: envelope([]))
    assert result.request is None
    assert result.errors == ("NO_ADAPTABLE_ROWS",)


def test_bitget_rejects_unsupported_and_calendar_intervals():
    assert call(timeframe="2m").errors == ("BITGET_INTERVAL_UNSUPPORTED",)
    assert call(timeframe="1w").errors == ("BITGET_INTERVAL_UNSUPPORTED",)
    assert call(timeframe="1M").errors == ("BITGET_INTERVAL_UNSUPPORTED",)


def test_bitget_rejects_invalid_symbol_window_and_limits():
    assert call(symbol="BTC-USDT").errors == ("BITGET_SYMBOL_FORMAT_INVALID",)
    assert call(end_time_ms=BASE - 1).errors == ("TIME_WINDOW_INVALID",)
    assert call(limit=101).errors == ("REQUEST_LIMITS_INVALID",)


def test_bitget_rejects_non_finite_timeout_and_backoff():
    import math
    assert call(timeout=math.inf).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(backoff_seconds=math.nan).errors == ("REQUEST_LIMITS_INVALID",)


def test_bitget_enforces_90_day_maximum_request_window():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        return envelope([])

    result = call(
        timeframe="1d", start_time_ms=BASE,
        end_time_ms=BASE + 180 * 86_400_000,
        as_of_ms=BASE + 180 * 86_400_000,
        transport=transport,
    )
    assert result.request is None
    assert len(calls) == 3
    assert all(
        int(item["endTime"]) - int(item["startTime"]) <= 90 * 86_400_000
        for item in calls
    )


def test_bitget_response_with_more_rows_than_limit_does_not_corrupt_result():
    rows = [row(BASE + i * 60_000) for i in range(3)]
    calls = []

    def transport(*_):
        calls.append(1)
        return envelope(rows) if len(calls) == 1 else envelope([])

    result = call(limit=2, transport=transport)
    assert result.request is not None
    assert result.accepted_rows == 2
    assert any("BITGET_ROW_OUTSIDE_PAGE_WINDOW" in item for item in result.warnings)


def test_bitget_continues_after_empty_early_window_for_later_listed_symbol_data():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        if len(calls) == 1:
            return envelope([])
        return envelope([row(BASE + 90 * 86_400_000)])

    result = call(
        timeframe="1d", end_time_ms=BASE + 180 * 86_400_000,
        as_of_ms=BASE + 180 * 86_400_000, transport=transport,
    )
    assert result.request is not None
    assert result.accepted_rows == 1
    assert result.request.candles[0].open_time_ms == BASE + 90 * 86_400_000
    assert result.pages == 3
    assert any("BITGET_EMPTY_PAGE_CONTINUED" in item for item in result.warnings)
