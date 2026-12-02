from technical_brain.adapters.gate import GateProviderError, fetch_gate_spot_ohlcv

BASE = 1_704_067_200_000


def row(ts_ms, *, quote="1100", close="11", high="12", low="9",
        opened="10", base=None, closed=True):
    fields = [str(ts_ms // 1000), quote, close, high, low, opened]
    if base is None:
        fields.append(str(closed).lower())
    else:
        fields.extend([base, str(closed).lower()])
    return fields


def call(**kw):
    args = dict(
        symbol="BTC_USDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 120_000,
        transport=lambda *_: [row(BASE), row(BASE + 60_000)],
    )
    args.update(kw)
    return fetch_gate_spot_ohlcv(**args)


def test_gate_maps_documented_spot_schema_and_quote_volume_unit():
    calls = []
    result = fetch_gate_spot_ohlcv(
        symbol="btc_usdt", timeframe="1m", start_time_ms=BASE,
        end_time_ms=BASE + 120_000, as_of_ms=BASE + 120_000,
        transport=lambda url, params, timeout: (
            calls.append((url, dict(params), timeout))
            or [row(BASE), row(BASE + 60_000)]
        ),
    )
    assert result.request is not None
    assert result.provider == "gate" and result.market_type == "spot"
    assert result.symbol == "BTC_USDT"
    assert result.volume_unit == "quote"
    assert [c.open_time_ms for c in result.request.candles] == [BASE, BASE + 60_000]
    first = result.request.candles[0]
    assert (first.open, first.high, first.low, first.close, first.volume) == (10, 12, 9, 11, 1100)
    assert first.close_time_ms == BASE + 59_999
    assert calls[0][0].endswith("/api/v4/spot/candlesticks")
    assert calls[0][1] == {
        "currency_pair": "BTC_USDT", "from": BASE // 1000,
        "to": (BASE + 120_000) // 1000, "interval": "1m",
    }
    assert "limit" not in calls[0][1]


def test_gate_uses_base_volume_when_extended_response_supplies_it():
    result = call(transport=lambda *_: [
        row(BASE, quote="1000", base="10"),
        row(BASE + 60_000, quote="1200", base="12"),
    ])
    assert result.request is not None
    assert result.volume_unit == "base"
    assert [c.volume for c in result.request.candles] == [10, 12]


def test_gate_paginates_by_non_overlapping_time_windows():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        stamp = BASE if len(calls) == 1 else BASE + 120_000
        return [row(stamp)]

    result = call(limit=2, as_of_ms=BASE + 180_000, transport=transport)
    assert result.request is not None and result.pages == 2
    assert result.received_rows == result.accepted_rows == 2
    assert calls[0]["from"] == BASE // 1000
    assert calls[0]["to"] == BASE // 1000 + 60
    assert calls[1]["from"] == calls[0]["to"] + 1
    assert calls[1]["to"] == (BASE + 120_000) // 1000


def test_gate_excludes_provider_marked_open_candles():
    result = call(transport=lambda *_: [
        row(BASE, closed=False), row(BASE + 60_000, closed=True)
    ])
    assert result.request is not None
    assert len(result.request.candles) == 1
    assert result.request.candles[0].open_time_ms == BASE + 60_000
    assert any("GATE_OPEN_CANDLE_EXCLUDED" in item for item in result.warnings)


def test_gate_excludes_candles_not_closed_by_as_of_cutoff():
    result = call(as_of_ms=BASE + 30_000, transport=lambda *_: [row(BASE)])
    assert result.request is None
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors


def test_gate_isolates_malformed_rows_and_keeps_valid_rows():
    result = call(transport=lambda *_: [["bad"], row(BASE)])
    assert result.request is not None
    assert result.received_rows == 2 and result.accepted_rows == 1
    assert any("GATE_ROW_MALFORMED" in item for item in result.warnings)


def test_gate_rejects_mixed_volume_units_in_one_response():
    result = call(transport=lambda *_: [
        row(BASE, base="10"), row(BASE + 60_000, base=None)
    ])
    assert result.request is None
    assert result.errors == ("GATE_VOLUME_UNIT_MIXED_WITHIN_RESPONSE",)


def test_gate_rejects_non_list_response_envelope():
    result = call(transport=lambda *_: {"label": "INVALID_PARAM", "message": "bad"})
    assert result.request is None
    assert result.errors == ("GATE_RESPONSE_SHAPE_INVALID",)


def test_gate_retries_http_429_using_retry_after():
    calls, delays = [], []

    def transport(*_):
        calls.append(1)
        if len(calls) == 1:
            raise GateProviderError("limited", status_code=429, retry_after="1.5")
        return [row(BASE)]

    result = call(transport=transport, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [1.5]


def test_gate_retries_server_errors_but_not_client_errors():
    calls = []

    def transient(*_):
        calls.append(1)
        if len(calls) == 1:
            raise GateProviderError("server", status_code=503)
        return [row(BASE)]

    result = call(transport=transient, sleep=lambda _: None)
    assert result.request is not None and len(calls) == 2

    calls.clear()

    def client_error(*_):
        calls.append(1)
        raise GateProviderError("bad request", status_code=400)

    result = call(transport=client_error, sleep=lambda _: None)
    assert result.request is None and len(calls) == 1


def test_gate_network_retries_are_bounded():
    calls = []

    def offline(*_):
        calls.append(1)
        raise GateProviderError("offline")

    result = call(transport=offline, max_retries=1, sleep=lambda _: None)
    assert result.request is None and len(calls) == 2
    assert result.errors == ("offline",)


def test_gate_empty_pages_are_not_fabricated():
    result = call(transport=lambda *_: [])
    assert result.request is None
    assert result.errors == ("NO_ADAPTABLE_ROWS",)


def test_gate_rejects_unsupported_and_calendar_month_intervals():
    assert call(timeframe="2m").errors == ("GATE_INTERVAL_UNSUPPORTED",)
    assert call(timeframe="30d").errors == ("GATE_INTERVAL_UNSUPPORTED",)


def test_gate_supports_fixed_seven_day_interval():
    result = call(timeframe="7d", as_of_ms=BASE + 604_800_000, transport=lambda *_: [row(BASE)])
    assert result.request is not None
    assert result.request.timeframe == "7d"
    assert result.request.candles[0].close_time_ms == BASE + 604_800_000 - 1


def test_gate_rejects_invalid_symbol_window_and_limits():
    assert call(symbol="BTCUSDT").errors == ("GATE_SYMBOL_FORMAT_INVALID",)
    assert call(end_time_ms=BASE - 1).errors == ("TIME_WINDOW_INVALID",)
    assert call(limit=1001).errors == ("REQUEST_LIMITS_INVALID",)


def test_gate_rejects_non_finite_timeout_and_backoff():
    import math
    assert call(timeout=math.inf).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(backoff_seconds=math.nan).errors == ("REQUEST_LIMITS_INVALID",)


def test_gate_string_false_closed_flag_is_excluded():
    result = call(transport=lambda *_: [row(BASE, closed="false")])
    assert result.request is None
    assert any("GATE_OPEN_CANDLE_EXCLUDED" in item for item in result.warnings)
