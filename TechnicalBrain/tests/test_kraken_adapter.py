from technical_brain.adapters.kraken import KrakenProviderError, fetch_kraken_spot_ohlcv

BASE = 1_704_067_200_000


def row(ts_ms, *, opened="10", high="12", low="9", closed="11",
        vwap="10.5", volume="100", count=12):
    return [ts_ms // 1000, opened, high, low, closed, vwap, volume, count]


def envelope(rows, errors=None, pair_key="XXBTZUSD", last=BASE // 1000 + 180):
    result = {"last": last}
    if pair_key is not None:
        result[pair_key] = rows
    return {"error": errors or [], "result": result}


def call(**kw):
    args = dict(
        symbol="XBTUSD", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 180_000,
        transport=lambda *_: envelope([
            row(BASE), row(BASE + 60_000), row(BASE + 120_000)
        ]),
    )
    args.update(kw)
    return fetch_kraken_spot_ohlcv(**args)


def test_kraken_maps_official_ohlc_schema_and_uses_base_volume():
    calls = []

    def transport(url, params, timeout):
        calls.append((url, dict(params), timeout))
        return envelope([
            row(BASE), row(BASE + 60_000), row(BASE + 120_000)
        ])

    result = call(transport=transport)
    assert result.request is not None
    assert result.provider == "kraken" and result.market_type == "spot"
    assert result.symbol == "XBTUSD"
    assert result.pages == 1 and result.received_rows == 3
    assert result.accepted_rows == 2
    first, second = result.request.candles
    assert (first.open, first.high, first.low, first.close, first.volume) == (10, 12, 9, 11, 100)
    assert first.close_time_ms == BASE + 59_999
    assert second.open_time_ms == BASE + 60_000
    assert calls[0][0].endswith("/0/public/OHLC")
    assert calls[0][1] == {"pair": "XBTUSD", "interval": 1, "since": BASE // 1000}
    assert "KRAKEN_CURRENT_UNCOMMITTED_ROW_EXCLUDED" in result.warnings


def test_kraken_always_discards_final_uncommitted_row():
    result = call(transport=lambda *_: envelope([row(BASE), row(BASE + 60_000)]))
    assert result.request is not None
    assert result.accepted_rows == 1
    assert result.request.candles[0].open_time_ms == BASE


def test_kraken_rejects_requested_window_older_than_720_row_horizon():
    result = call(
        transport=lambda *_: envelope([
            row(BASE + 60_000), row(BASE + 120_000), row(BASE + 180_000)
        ])
    )
    assert result.request is None
    assert result.errors == ("KRAKEN_HISTORY_WINDOW_UNAVAILABLE_720_LIMIT",)
    assert any("KRAKEN_OLDEST_AVAILABLE_OPEN_MS" in item for item in result.warnings)


def test_kraken_filters_rows_outside_requested_end():
    result = call(
        end_time_ms=BASE + 60_000,
        transport=lambda *_: envelope([
            row(BASE), row(BASE + 60_000), row(BASE + 120_000)
        ]),
    )
    assert result.request is not None
    assert [c.open_time_ms for c in result.request.candles] == [BASE, BASE + 60_000]


def test_kraken_uses_supported_interval_minutes():
    calls = []
    result = call(
        timeframe="4h", as_of_ms=BASE + 14_400_000,
        transport=lambda url, params, timeout: (
            calls.append(dict(params))
            or envelope([row(BASE), row(BASE + 14_400_000)])
        ),
    )
    assert result.request is not None
    assert calls[0]["interval"] == 240


def test_kraken_rejects_unsupported_intervals_and_bad_pair():
    assert call(timeframe="2h").errors == ("KRAKEN_INTERVAL_UNSUPPORTED",)
    assert call(timeframe="1M").errors == ("KRAKEN_INTERVAL_UNSUPPORTED",)
    assert call(symbol="BTC-USDT-PERP").errors == ("KRAKEN_PAIR_FORMAT_INVALID",)


def test_kraken_handles_api_error_envelope_and_ambiguous_pair_result():
    assert call(transport=lambda *_: {"error": ["EGeneral:Invalid arguments"], "result": {}}).errors == (
        "KRAKEN_API_ERROR:EGeneral:Invalid arguments",
    )
    assert call(transport=lambda *_: envelope([], pair_key=None)).errors == (
        "KRAKEN_PAIR_RESULT_AMBIGUOUS",
    )


def test_kraken_retries_api_rate_limit_with_backoff():
    calls, delays = [], []

    def transport(*_):
        calls.append(1)
        if len(calls) == 1:
            return envelope([], errors=["EAPI:Rate limit exceeded"])
        return envelope([row(BASE), row(BASE + 60_000)])

    result = call(transport=transport, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [1.0]


def test_kraken_retries_http_429_and_server_errors():
    calls, delays = [], []

    def limited(*_):
        calls.append(1)
        if len(calls) == 1:
            raise KrakenProviderError("limited", status_code=429, retry_after="2")
        return envelope([row(BASE), row(BASE + 60_000)])

    result = call(transport=limited, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [2.0]

    calls.clear()

    def server(*_):
        calls.append(1)
        if len(calls) == 1:
            raise KrakenProviderError("server", status_code=503)
        return envelope([row(BASE), row(BASE + 60_000)])

    result = call(transport=server, sleep=lambda _: None)
    assert result.request is not None and len(calls) == 2


def test_kraken_does_not_retry_client_errors():
    calls = []

    def client(*_):
        calls.append(1)
        raise KrakenProviderError("bad request", status_code=400)

    result = call(transport=client, sleep=lambda _: None)
    assert result.request is None and len(calls) == 1


def test_kraken_network_retry_is_bounded():
    calls = []

    def offline(*_):
        calls.append(1)
        raise KrakenProviderError("offline")

    result = call(transport=offline, max_retries=1, sleep=lambda _: None)
    assert result.request is None and len(calls) == 2
    assert result.errors == ("offline",)


def test_kraken_isolates_malformed_rows_and_keeps_valid_rows():
    result = call(transport=lambda *_: envelope([
        ["bad"], row(BASE), row(BASE + 60_000)
    ]))
    assert result.request is not None
    assert result.accepted_rows == 1
    assert any("KRAKEN_ROW_MALFORMED" in item for item in result.warnings)


def test_kraken_rejects_response_over_720_rows():
    rows = [row(BASE + i * 60_000) for i in range(721)]
    result = call(transport=lambda *_: envelope(rows))
    assert result.request is None
    assert result.errors == ("KRAKEN_RESPONSE_EXCEEDS_720_ROWS",)


def test_kraken_empty_and_current_only_responses_do_not_create_candles():
    assert call(transport=lambda *_: envelope([])).errors == ("NO_ADAPTABLE_ROWS",)
    assert call(transport=lambda *_: envelope([row(BASE)])).errors == ("NO_ADAPTABLE_ROWS",)


def test_kraken_rejects_invalid_request_parameters():
    assert call(end_time_ms=BASE - 1).errors == ("TIME_WINDOW_INVALID",)
    assert call(timeout=0).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(max_retries=-1).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(symbol="").errors == ("SYMBOL_EMPTY",)
