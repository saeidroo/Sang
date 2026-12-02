from technical_brain.adapters.htx import HTXProviderError, fetch_htx_spot_ohlcv

BASE = 1_704_067_200_000


def row(ts_ms, *, opened=10, high=12, low=9, closed=11,
        amount=100, vol=1100, count=8):
    return {
        "id": ts_ms // 1000, "open": opened, "high": high,
        "low": low, "close": closed, "amount": amount,
        "vol": vol, "count": count,
    }


def envelope(rows, status="ok", **extra):
    result = {"status": status, "ts": BASE + 999, "data": rows}
    result.update(extra)
    return result


def call(**kw):
    args = dict(
        symbol="btcusdt", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 180_000,
        transport=lambda *_: envelope([
            row(BASE + 120_000), row(BASE + 60_000), row(BASE)
        ]),
    )
    args.update(kw)
    return fetch_htx_spot_ohlcv(**args)


def test_htx_maps_official_kline_schema_and_base_volume():
    calls = []

    def transport(url, params, timeout):
        calls.append((url, dict(params), timeout))
        return envelope([row(BASE + 60_000), row(BASE)])

    result = call(transport=transport)
    assert result.request is not None
    assert result.provider == "htx" and result.market_type == "spot"
    assert result.symbol == "btcusdt"
    assert result.received_rows == result.accepted_rows == 2
    first = result.request.candles[0]
    assert (first.open, first.high, first.low, first.close, first.volume) == (10, 12, 9, 11, 100)
    assert first.close_time_ms == BASE + 59_999
    assert calls[0][0].endswith("/market/history/kline")
    assert calls[0][1] == {"symbol": "btcusdt", "period": "1min", "size": "2000"}


def test_htx_uses_amount_base_volume_not_quote_turnover():
    result = call(transport=lambda *_: envelope([row(BASE, amount=3.25, vol=99999)]))
    assert result.request is not None
    assert result.request.candles[0].volume == 3.25


def test_htx_rejects_requested_window_older_than_latest_2000_rows():
    result = call(
        transport=lambda *_: envelope([
            row(BASE + 60_000), row(BASE + 120_000), row(BASE + 180_000)
        ])
    )
    assert result.request is None
    assert result.errors == ("HTX_HISTORY_WINDOW_UNAVAILABLE_2000_LIMIT",)
    assert any("HTX_OLDEST_AVAILABLE_OPEN_MS" in item for item in result.warnings)


def test_htx_filters_rows_outside_requested_end():
    result = call(
        end_time_ms=BASE + 60_000,
        transport=lambda *_: envelope([
            row(BASE + 120_000), row(BASE + 60_000), row(BASE)
        ]),
    )
    assert result.request is not None
    assert [c.open_time_ms for c in result.request.candles] == [BASE, BASE + 60_000]


def test_htx_maps_supported_periods():
    expected = {
        "1m": "1min", "5m": "5min", "15m": "15min",
        "30m": "30min", "1h": "60min", "4h": "4hour",
        "1d": "1day", "1w": "1week",
    }
    for timeframe, period in expected.items():
        calls = []
        duration = {
            "1m": 60_000, "5m": 300_000, "15m": 900_000,
            "30m": 1_800_000, "1h": 3_600_000,
            "4h": 14_400_000, "1d": 86_400_000,
            "1w": 604_800_000,
        }[timeframe]
        result = call(
            timeframe=timeframe,
            end_time_ms=BASE + duration,
            as_of_ms=BASE + duration * 2,
            transport=lambda url, params, timeout: (
                calls.append(dict(params))
                or envelope([row(BASE + duration), row(BASE)])
            ),
        )
        assert result.request is not None
        assert calls[0]["period"] == period


def test_htx_marks_singapore_timezone_daily_weekly_boundaries():
    daily = call(
        timeframe="1d", as_of_ms=BASE + 86_400_000,
        end_time_ms=BASE + 86_400_000,
        transport=lambda *_: envelope([row(BASE)]),
    )
    assert daily.request is not None
    assert daily.request.candles[0].open_time_ms == BASE
    assert "HTX_DAILY_WEEKLY_BOUNDARIES_SINGAPORE_TIME" in daily.warnings

    weekly = call(
        timeframe="1w", as_of_ms=BASE + 604_800_000,
        end_time_ms=BASE + 604_800_000,
        transport=lambda *_: envelope([row(BASE)]),
    )
    assert weekly.request is not None
    assert "HTX_DAILY_WEEKLY_BOUNDARIES_SINGAPORE_TIME" in weekly.warnings


def test_htx_rejects_unsupported_calendar_periods_and_bad_symbol():
    assert call(timeframe="2h").errors == ("HTX_INTERVAL_UNSUPPORTED",)
    assert call(timeframe="1M").errors == ("HTX_INTERVAL_UNSUPPORTED",)
    assert call(timeframe="1y").errors == ("HTX_INTERVAL_UNSUPPORTED",)
    assert call(symbol="BTC-USDT").errors == ("HTX_SYMBOL_FORMAT_INVALID",)


def test_htx_handles_api_errors_and_invalid_envelopes():
    assert call(transport=lambda *_: envelope([], status="error", **{
        "err-code": "invalid-parameter", "err-msg": "invalid symbol"
    })).errors == ("HTX_API_ERROR:invalid-parameter:invalid symbol",)
    assert call(transport=lambda *_: {"status": "ok", "data": {}}).errors == (
        "HTX_RESPONSE_DATA_INVALID",
    )


def test_htx_retries_http_429_and_server_errors():
    calls, delays = [], []

    def limited(*_):
        calls.append(1)
        if len(calls) == 1:
            raise HTXProviderError("limited", status_code=429, retry_after="1.25")
        return envelope([row(BASE)])

    result = call(transport=limited, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [1.25]

    calls.clear()

    def server(*_):
        calls.append(1)
        if len(calls) == 1:
            raise HTXProviderError("server", status_code=503)
        return envelope([row(BASE)])

    result = call(transport=server, sleep=lambda _: None)
    assert result.request is not None and len(calls) == 2


def test_htx_retries_json_rate_limit_errors():
    calls, delays = [], []

    def limited(*_):
        calls.append(1)
        if len(calls) == 1:
            return envelope([], status="error", **{
                "err-code": "rate-limit", "err-msg": "too many requests"
            })
        return envelope([row(BASE)])

    result = call(transport=limited, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [0.5]


def test_htx_does_not_retry_client_errors():
    calls = []

    def client(*_):
        calls.append(1)
        raise HTXProviderError("bad request", status_code=400)

    result = call(transport=client, sleep=lambda _: None)
    assert result.request is None and len(calls) == 1


def test_htx_network_retry_is_bounded():
    calls = []

    def offline(*_):
        calls.append(1)
        raise HTXProviderError("offline")

    result = call(transport=offline, max_retries=1, sleep=lambda _: None)
    assert result.request is None and len(calls) == 2
    assert result.errors == ("offline",)


def test_htx_isolates_malformed_rows_and_keeps_valid_rows():
    result = call(transport=lambda *_: envelope([
        {"id": "bad"}, row(BASE + 60_000), row(BASE)
    ]))
    assert result.request is not None
    assert result.accepted_rows == 2
    assert any("HTX_ROW_MALFORMED" in item for item in result.warnings)


def test_htx_cutoff_excludes_incomplete_candle():
    result = call(
        end_time_ms=BASE + 60_000, as_of_ms=BASE + 30_000,
        transport=lambda *_: envelope([row(BASE + 60_000), row(BASE)]),
    )
    assert result.request is None
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors


def test_htx_empty_history_does_not_fabricate_candles():
    result = call(transport=lambda *_: envelope([]))
    assert result.request is None
    assert result.errors == ("NO_ADAPTABLE_ROWS",)


def test_htx_rejects_size_over_2000_and_invalid_windows():
    assert call(size=2001).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(size=0).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(end_time_ms=BASE - 1).errors == ("TIME_WINDOW_INVALID",)
    assert call(timeout=0).errors == ("REQUEST_LIMITS_INVALID",)


def test_htx_rejects_response_larger_than_requested_size():
    result = call(size=1, transport=lambda *_: envelope([row(BASE), row(BASE + 60_000)]))
    assert result.request is None
    assert result.errors == ("HTX_RESPONSE_EXCEEDS_REQUESTED_SIZE",)
