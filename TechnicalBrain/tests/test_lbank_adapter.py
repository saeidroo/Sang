from technical_brain.adapters.lbank import LBankProviderError, fetch_lbank_spot_ohlcv

BASE = 1_704_067_200_000


def row(ts, opened="10", high="12", low="9", closed="11", qty="100", amount="1100"):
    return {
        "timestamp": str(ts), "open": opened, "high": high, "low": low,
        "close": closed, "qty": qty, "amount": amount,
    }


def envelope(rows, code=200, message="Success"):
    return {"code": code, "message": message, "data": {"list": rows}, "extras": None}


def call(**kw):
    args = dict(
        symbol="BTC_USDT", timeframe="1m", start_time_ms=BASE,
        end_time_ms=BASE + 120_000, as_of_ms=BASE + 180_000,
        timestamp_semantics="open",
        transport=lambda *_: envelope([
            row(BASE + 120_000), row(BASE + 60_000), row(BASE)
        ]),
        sleep=lambda _: None,
    )
    args.update(kw)
    return fetch_lbank_spot_ohlcv(**args)


def test_lbank_maps_v3_spot_schema_and_base_qty():
    calls = []
    def transport(url, body, timeout):
        calls.append((url, dict(body), timeout))
        return envelope([row(BASE + 60_000), row(BASE)])
    result = call(transport=transport)
    assert result.request is not None
    assert (result.provider, result.market_type, result.symbol) == ("lbank", "spot", "btc_usdt")
    assert result.accepted_rows == 2
    candle = result.request.candles[0]
    assert (candle.open, candle.high, candle.low, candle.close, candle.volume) == (10, 12, 9, 11, 100)
    assert candle.close_time_ms == BASE + 59_999
    assert calls[0][0] == "https://openapi.lbank.com/api/v3/market/kline"
    assert calls[0][1] == {
        "category": "spot", "symbol": "btc_usdt", "interval": "1m",
        "startTime": BASE, "endTime": BASE + 120_000, "limit": 1000,
    }


def test_lbank_requires_explicit_timestamp_semantics_confirmation():
    result = call(timestamp_semantics=None)
    assert result.request is None
    assert result.errors == ("LBANK_TIMESTAMP_SEMANTICS_CONFIRMATION_REQUIRED",)


def test_lbank_never_uses_quote_turnover_as_volume():
    result = call(transport=lambda *_: envelope([row(BASE, qty="2.75", amount="99999")]))
    assert result.request is not None
    assert result.request.candles[0].volume == 2.75


def test_lbank_maps_supported_fixed_intraday_intervals():
    expected = {
        "1m": (60_000, "1m"), "3m": (180_000, "3m"),
        "5m": (300_000, "5m"), "15m": (900_000, "15m"),
        "30m": (1_800_000, "30m"), "1h": (3_600_000, "1h"),
        "2h": (7_200_000, "2h"), "4h": (14_400_000, "4h"),
        "6h": (21_600_000, "6h"), "8h": (28_800_000, "8h"),
        "12h": (43_200_000, "12h"),
    }
    for timeframe, (duration, interval) in expected.items():
        seen = []
        result = call(
            timeframe=timeframe, end_time_ms=BASE + duration,
            as_of_ms=BASE + duration * 2,
            transport=lambda url, body, timeout: (
                seen.append(dict(body))
                or envelope([row(BASE), row(BASE + duration)])
            ),
        )
        assert result.request is not None, (timeframe, result.errors, result.warnings)
        assert seen[0]["interval"] == interval


def test_lbank_paginates_by_aligned_time_windows_and_continues_after_empty_page():
    calls = []
    def transport(url, body, timeout):
        calls.append(dict(body))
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


def test_lbank_rejects_bad_symbols_intervals_and_limits():
    assert call(symbol="BTC-USDT").errors == ("LBANK_SPOT_SYMBOL_FORMAT_INVALID",)
    assert call(symbol="BTCUSDT").errors == ("LBANK_SPOT_SYMBOL_FORMAT_INVALID",)
    assert call(timeframe="1d").errors == ("LBANK_INTERVAL_UNSUPPORTED",)
    assert call(timeframe="1w").errors == ("LBANK_INTERVAL_UNSUPPORTED",)
    assert call(limit=1001).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(max_pages=0).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(end_time_ms=BASE - 1).errors == ("TIME_WINDOW_INVALID",)


def test_lbank_isolates_malformed_rows_and_bad_response_shapes():
    result = call(transport=lambda *_: envelope([{"timestamp": "bad"}, row(BASE)]))
    assert result.request is not None and result.accepted_rows == 1
    assert any("LBANK_ROW_MALFORMED" in warning for warning in result.warnings)
    assert call(transport=lambda *_: {"code": 200, "data": []}).errors == (
        "LBANK_RESPONSE_DATA_INVALID",
    )
    assert call(transport=lambda *_: []).errors == ("LBANK_RESPONSE_ENVELOPE_INVALID",)


def test_lbank_retries_http_rate_limit_and_server_errors():
    calls, delays = [], []
    def limited(*_):
        calls.append(1)
        if len(calls) == 1:
            raise LBankProviderError("limited", status_code=429, retry_after="1.25")
        return envelope([row(BASE)])
    result = call(transport=limited, sleep=delays.append)
    assert result.request is not None and len(calls) == 2
    assert delays == [1.25]


def test_lbank_retries_api_rate_limit_with_bounded_attempts():
    calls = []
    def limited(*_):
        calls.append(1)
        if len(calls) <= 2:
            return envelope([], code=10004, message="too frequent")
        return envelope([row(BASE)])
    result = call(transport=limited, max_retries=2)
    assert result.request is not None and len(calls) == 3


def test_lbank_does_not_retry_non_retryable_api_errors():
    calls = []
    def bad(*_):
        calls.append(1)
        return envelope([], code=400, message="bad parameters")
    result = call(transport=bad)
    assert result.request is None and len(calls) == 1
    assert "LBANK_API_ERROR:400" in result.errors[0]


def test_lbank_cutoff_excludes_open_candles_and_does_not_fabricate_rows():
    result = call(
        end_time_ms=BASE + 60_000, as_of_ms=BASE + 30_000,
        transport=lambda *_: envelope([row(BASE), row(BASE + 60_000)]),
    )
    assert result.request is None
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors
    empty = call(transport=lambda *_: envelope([]))
    assert empty.request is None and empty.errors == ("NO_ADAPTABLE_ROWS",)


def test_lbank_max_pages_guard_prevents_partial_history():
    result = call(
        end_time_ms=BASE + 300 * 60_000, limit=2, max_pages=1,
        transport=lambda *_: envelope([row(BASE), row(BASE + 60_000)]),
    )
    assert result.request is None
    assert result.errors == ("LBANK_MAX_PAGES_REACHED",)
