from technical_brain.adapters.bingx import BingXProviderError, fetch_bingx_spot_ohlcv

BASE = 1_704_067_200_000


def row(ts, opened="10", high="12", low="9", closed="11", volume="100", duration=60_000):
    return [ts, opened, high, low, closed, volume, ts + duration - 1, "1100"]


def envelope(data, code=0, msg=""):
    return {"code": code, "msg": msg, "data": data}


def call(**kw):
    args = dict(
        symbol="BTC-USDT", timeframe="1m", start_time_ms=BASE,
        end_time_ms=BASE + 120_000, as_of_ms=BASE + 180_000,
        transport=lambda *_: envelope([row(BASE), row(BASE + 60_000), row(BASE + 120_000)]),
        sleep=lambda _: None,
    )
    args.update(kw)
    return fetch_bingx_spot_ohlcv(**args)


def test_bingx_maps_official_spot_schema_and_keeps_explicit_close_time():
    calls = []
    def transport(url, params, timeout):
        calls.append((url, dict(params)))
        return envelope([row(BASE + 60_000), row(BASE)])
    result = call(transport=transport)
    assert result.request is not None
    assert (result.provider, result.market_type, result.symbol) == ("bingx", "spot", "BTC-USDT")
    assert result.accepted_rows == 2
    candle = result.request.candles[0]
    assert (candle.open, candle.high, candle.low, candle.close, candle.volume) == (10, 12, 9, 11, 100)
    assert candle.close_time_ms == BASE + 59_999
    assert calls[0][0].endswith("/openApi/spot/v2/market/kline")
    assert result.source_endpoints == ("/openApi/spot/v2/market/kline",)
    assert calls[0][1] == {
        "symbol": "BTC-USDT", "interval": "1m",
        "startTime": BASE, "endTime": BASE + 120_000, "limit": 500,
    }


def test_bingx_falls_back_to_historical_kline_for_same_spot_window():
    calls = []

    def transport(url, params, timeout):
        calls.append((url, dict(params)))
        if url.endswith("/openApi/spot/v2/market/kline"):
            return envelope([], code=100204, msg="maximum current history window")
        if url.endswith("/openApi/market/his/v1/kline"):
            return envelope([row(BASE), row(BASE + 60_000)])
        raise AssertionError(f"Unexpected BingX endpoint: {url}")

    result = call(transport=transport)

    assert result.request is not None
    assert result.accepted_rows == 2
    assert len(calls) == 2
    assert calls[0][1] == calls[1][1]
    assert calls[0][0].endswith("/openApi/spot/v2/market/kline")
    assert calls[1][0].endswith("/openApi/market/his/v1/kline")
    assert result.source_endpoints == ("/openApi/market/his/v1/kline",)
    assert "BINGX_SPOT_V2_KLINE_100204_FALLBACK_TO_HISTORICAL_KLINE" in result.warnings


def test_bingx_fails_closed_when_both_same_market_routes_have_no_data():
    calls = []

    def empty(url, params, timeout):
        calls.append(url)
        return envelope([], code=100204, msg="no data found")

    result = call(transport=empty)

    assert result.request is None
    assert len(calls) == 2
    assert calls[0].endswith("/openApi/spot/v2/market/kline")
    assert calls[1].endswith("/openApi/market/his/v1/kline")
    assert "BINGX_API_ERROR:100204:no data found" in result.errors[0]
    assert "BINGX_SPOT_V2_KLINE_100204_FALLBACK_TO_HISTORICAL_KLINE" in result.warnings


def test_bingx_paginates_by_time_window_and_continues_after_empty_page():
    calls = []
    def transport(url, params, timeout):
        calls.append(dict(params))
        if len(calls) == 1:
            return envelope([])
        return envelope([row(BASE + 120_000), row(BASE + 180_000)])
    result = call(
        end_time_ms=BASE + 180_000, as_of_ms=BASE + 300_000,
        limit=2, transport=transport,
    )
    assert result.request is not None
    assert result.pages == 2 and result.accepted_rows == 2
    assert calls[1]["startTime"] == BASE + 120_000


def test_bingx_maps_supported_fixed_intervals():
    expected = {
        "1m": (60_000, "1m"), "3m": (180_000, "3m"),
        "5m": (300_000, "5m"), "15m": (900_000, "15m"),
        "30m": (1_800_000, "30m"), "1h": (3_600_000, "1h"),
        "2h": (7_200_000, "2h"), "4h": (14_400_000, "4h"),
        "6h": (21_600_000, "6h"), "8h": (28_800_000, "8h"),
        "12h": (43_200_000, "12h"), "1d": (86_400_000, "1d"),
        "3d": (259_200_000, "3d"), "1w": (604_800_000, "1w"),
    }
    for tf, (duration, interval) in expected.items():
        seen = []
        result = call(
            timeframe=tf, end_time_ms=BASE + duration,
            as_of_ms=BASE + duration * 2,
            transport=lambda url, params, timeout: (
                seen.append(dict(params)) or envelope([
                    row(BASE, duration=duration),
                    row(BASE + duration, duration=duration),
                ])
            ),
        )
        assert result.request is not None, (tf, result.errors, result.warnings)
        assert seen[0]["interval"] == interval


def test_bingx_aligns_weekly_candles_to_monday_utc():
    monday = BASE
    result = call(
        timeframe="1w", end_time_ms=monday + 604_800_000,
        as_of_ms=monday + 1_209_600_000,
        transport=lambda *_: envelope([
            row(monday, duration=604_800_000),
            row(monday + 604_800_000, duration=604_800_000),
        ]),
    )
    assert result.request is not None
    assert result.request.candles[0].open_time_ms == monday


def test_bingx_rejects_bad_symbols_intervals_and_parameters():
    assert call(symbol="fUSD").errors == ("BINGX_SPOT_SYMBOL_FORMAT_INVALID",)
    assert call(symbol="BTC_USDT").errors == ("BINGX_SPOT_SYMBOL_FORMAT_INVALID",)
    assert call(timeframe="1M").errors == ("BINGX_INTERVAL_UNSUPPORTED",)
    assert call(limit=501).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(max_pages=0).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(end_time_ms=BASE - 1).errors == ("TIME_WINDOW_INVALID",)


def test_bingx_isolates_malformed_rows_and_rejects_bad_envelopes():
    result = call(transport=lambda *_: envelope([["bad"], row(BASE)]))
    assert result.request is not None and result.accepted_rows == 1
    assert any("BINGX_ROW_MALFORMED" in warning for warning in result.warnings)
    assert call(transport=lambda *_: {"data": []}).errors == ("NO_ADAPTABLE_ROWS",)
    assert call(transport=lambda *_: []).errors == ("BINGX_RESPONSE_SHAPE_INVALID",)


def test_bingx_retries_http_rate_limit_and_server_errors():
    calls, delays = [], []
    def limited(*_):
        calls.append(1)
        if len(calls) == 1:
            raise BingXProviderError("limited", status_code=429, retry_after="2")
        return envelope([row(BASE)])
    result = call(transport=limited, sleep=delays.append)
    assert result.request is not None and len(calls) == 2
    assert 2 in delays


def test_bingx_retries_json_rate_limit_with_bounded_attempts():
    calls = []
    def limited(*_):
        calls.append(1)
        if len(calls) <= 2:
            return envelope([], code=100410, msg="rate limit")
        return envelope([row(BASE)])
    result = call(transport=limited, max_retries=2)
    assert result.request is not None and len(calls) == 3


def test_bingx_does_not_retry_non_retryable_api_errors():
    calls = []
    def bad(*_):
        calls.append(1)
        return envelope([], code=100400, msg="invalid interval")
    result = call(transport=bad)
    assert result.request is None and len(calls) == 1
    assert "BINGX_API_ERROR:100400" in result.errors[0]


def test_bingx_cutoff_excludes_open_candles_and_does_not_invent_data():
    result = call(
        end_time_ms=BASE + 60_000, as_of_ms=BASE + 30_000,
        transport=lambda *_: envelope([row(BASE), row(BASE + 60_000)]),
    )
    assert result.request is None
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors
    empty = call(transport=lambda *_: envelope([]))
    assert empty.request is None and empty.errors == ("NO_ADAPTABLE_ROWS",)


def test_bingx_max_pages_guard_prevents_partial_history():
    result = call(
        end_time_ms=BASE + 300 * 60_000, limit=2, max_pages=1,
        transport=lambda *_: envelope([row(BASE), row(BASE + 60_000)]),
    )
    assert result.request is None
    assert result.errors == ("BINGX_MAX_PAGES_REACHED",)
