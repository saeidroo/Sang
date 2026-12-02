from technical_brain.adapters.coinbase import CoinbaseProviderError, fetch_coinbase_spot_ohlcv

BASE = 1_704_067_200_000


def row(ts_ms, *, low="9", high="12", opened="10", closed="11", volume="100"):
    return [ts_ms // 1000, low, high, opened, closed, volume]


def call(**kw):
    args = dict(
        symbol="BTC-USD", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 180_000,
        transport=lambda *_: [
            row(BASE + 120_000), row(BASE + 60_000), row(BASE)
        ],
    )
    args.update(kw)
    return fetch_coinbase_spot_ohlcv(**args)


def test_coinbase_maps_exchange_candle_schema_and_reverses_low_high_columns():
    calls = []

    def transport(url, params, timeout):
        calls.append((url, dict(params), timeout))
        return [row(BASE + 60_000), row(BASE)]

    result = call(transport=transport)
    assert result.request is not None
    assert result.provider == "coinbase" and result.market_type == "spot"
    assert result.symbol == "BTC-USD"
    assert result.received_rows == result.accepted_rows == 2
    first = result.request.candles[0]
    assert (first.open, first.high, first.low, first.close, first.volume) == (10, 12, 9, 11, 100)
    assert first.close_time_ms == BASE + 59_999
    assert calls[0][0].endswith("/products/BTC-USD/candles")
    assert calls[0][1] == {
        "start": "2024-01-01T00:00:00.000Z",
        "end": "2024-01-01T00:02:00.000Z",
        "granularity": "60",
    }


def test_coinbase_filters_preceding_bucket_for_unaligned_requested_start():
    result = call(
        start_time_ms=BASE + 30_000,
        transport=lambda *_: [
            row(BASE + 120_000), row(BASE + 60_000), row(BASE)
        ],
    )
    assert result.request is not None
    assert [c.open_time_ms for c in result.request.candles] == [BASE + 60_000, BASE + 120_000]
    assert any("COINBASE_ROW_OUTSIDE_PAGE_WINDOW" in item for item in result.warnings)


def test_coinbase_paginates_fixed_windows_and_deduplicates_outside_rows():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        if len(calls) == 1:
            return [row(BASE + 120_000), row(BASE + 60_000), row(BASE)]
        return [row(BASE + 180_000), row(BASE + 120_000)]

    result = call(
        end_time_ms=BASE + 180_000, limit=2, transport=transport,
    )
    assert result.request is not None and result.pages == 2
    assert result.accepted_rows == 4
    assert [c.open_time_ms for c in result.request.candles] == [
        BASE, BASE + 60_000, BASE + 120_000, BASE + 180_000
    ]
    assert calls[1]["start"] == "2024-01-01T00:02:00.000Z"


def test_coinbase_continues_pagination_when_a_window_has_no_trades():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        if len(calls) == 1:
            return []
        return [row(BASE + 180_000), row(BASE + 120_000)]

    result = call(
        end_time_ms=BASE + 180_000, limit=2, transport=transport,
    )
    assert result.request is not None
    assert result.pages == 2 and result.accepted_rows == 2
    assert any("COINBASE_ROW" not in item for item in result.warnings) or not result.warnings


def test_coinbase_maps_all_supported_granularity_values():
    expected = {
        "1m": 60, "5m": 300, "15m": 900,
        "1h": 3600, "6h": 21600, "1d": 86400,
    }
    for timeframe, seconds in expected.items():
        calls = []
        duration = seconds * 1000
        result = call(
            timeframe=timeframe,
            end_time_ms=BASE + duration,
            as_of_ms=BASE + duration * 2,
            transport=lambda url, params, timeout: (
                calls.append(dict(params))
                or [row(BASE + duration), row(BASE)]
            ),
        )
        assert result.request is not None
        assert calls[0]["granularity"] == str(seconds)


def test_coinbase_rejects_unsupported_interval_and_invalid_product_id():
    assert call(timeframe="4h").errors == ("COINBASE_INTERVAL_UNSUPPORTED",)
    assert call(timeframe="1w").errors == ("COINBASE_INTERVAL_UNSUPPORTED",)
    assert call(symbol="BTCUSD").errors == ("COINBASE_PRODUCT_ID_INVALID",)


def test_coinbase_rejects_bad_envelopes_and_api_error_objects():
    assert call(transport=lambda *_: {"message": "NotFound"}).errors == (
        "COINBASE_API_ERROR:NotFound",
    )
    assert call(transport=lambda *_: {"unexpected": []}).errors == (
        "COINBASE_RESPONSE_SHAPE_INVALID",
    )


def test_coinbase_rejects_response_over_300_candles():
    rows = [row(BASE + i * 60_000) for i in range(301)]
    result = call(transport=lambda *_: rows)
    assert result.request is None
    assert result.errors == ("COINBASE_RESPONSE_EXCEEDS_300_CANDLES",)


def test_coinbase_retries_http_429_and_server_errors():
    calls, delays = [], []

    def limited(*_):
        calls.append(1)
        if len(calls) == 1:
            raise CoinbaseProviderError("limited", status_code=429, retry_after="1.5")
        return [row(BASE), row(BASE + 60_000)]

    result = call(transport=limited, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [1.5]

    calls.clear()

    def server(*_):
        calls.append(1)
        if len(calls) == 1:
            raise CoinbaseProviderError("server", status_code=503)
        return [row(BASE), row(BASE + 60_000)]

    result = call(transport=server, sleep=lambda _: None)
    assert result.request is not None and len(calls) == 2


def test_coinbase_does_not_retry_client_errors():
    calls = []

    def client(*_):
        calls.append(1)
        raise CoinbaseProviderError("bad request", status_code=400)

    result = call(transport=client, sleep=lambda _: None)
    assert result.request is None and len(calls) == 1


def test_coinbase_network_retry_is_bounded():
    calls = []

    def offline(*_):
        calls.append(1)
        raise CoinbaseProviderError("offline")

    result = call(transport=offline, max_retries=1, sleep=lambda _: None)
    assert result.request is None and len(calls) == 2
    assert result.errors == ("offline",)


def test_coinbase_isolates_malformed_rows_and_keeps_valid_rows():
    result = call(transport=lambda *_: [["bad"], row(BASE + 60_000), row(BASE)])
    assert result.request is not None
    assert result.accepted_rows == 2
    assert any("COINBASE_ROW_MALFORMED" in item for item in result.warnings)


def test_coinbase_cutoff_excludes_incomplete_candle():
    result = call(
        end_time_ms=BASE + 60_000, as_of_ms=BASE + 30_000,
        transport=lambda *_: [row(BASE + 60_000), row(BASE)],
    )
    assert result.request is None
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors


def test_coinbase_empty_history_does_not_fabricate_candles():
    result = call(transport=lambda *_: [])
    assert result.request is None
    assert result.errors == ("NO_ADAPTABLE_ROWS",)


def test_coinbase_max_pages_guard_returns_no_partial_request():
    result = call(
        end_time_ms=BASE + 300 * 60_000, limit=2, max_pages=1,
        transport=lambda *_: [row(BASE), row(BASE + 60_000)],
    )
    assert result.request is None
    assert result.errors == ("COINBASE_MAX_PAGES_REACHED",)
    assert result.pages == 1


def test_coinbase_rejects_invalid_timeouts_limits_and_windows():
    assert call(end_time_ms=BASE - 1).errors == ("TIME_WINDOW_INVALID",)
    assert call(limit=301).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(max_pages=0).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(timeout=float("inf")).errors == ("REQUEST_LIMITS_INVALID",)
