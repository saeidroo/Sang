from technical_brain.adapters.bitfinex import BitfinexProviderError, fetch_bitfinex_spot_ohlcv

BASE = 1_704_067_200_000


def row(ts, opened=10, closed=11, high=12, low=9, volume=100):
    return [ts, opened, closed, high, low, volume]


def call(**kw):
    args = dict(
        symbol="tBTCUSD", timeframe="1m", start_time_ms=BASE,
        end_time_ms=BASE + 120_000, as_of_ms=BASE + 180_000,
        transport=lambda *_: [row(BASE), row(BASE + 60_000), row(BASE + 120_000)],
        sleep=lambda _: None,
    )
    args.update(kw)
    return fetch_bitfinex_spot_ohlcv(**args)


def test_bitfinex_maps_official_row_order_and_millisecond_timestamps():
    calls = []
    def transport(url, params, timeout):
        calls.append((url, dict(params)))
        return [row(BASE + 60_000), row(BASE)]
    result = call(transport=transport)
    assert result.request is not None
    assert (result.provider, result.market_type, result.symbol) == ("bitfinex", "spot", "tBTCUSD")
    assert result.accepted_rows == 2
    candle = result.request.candles[0]
    assert (candle.open, candle.close, candle.high, candle.low, candle.volume) == (10, 11, 12, 9, 100)
    assert candle.close_time_ms == BASE + 59_999
    assert calls[0][0].endswith("/candles/trade:1m:tBTCUSD/hist")
    assert calls[0][1] == {"sort": 1, "start": BASE, "end": BASE + 120_000, "limit": 10_000}


def test_bitfinex_paginates_by_exact_time_window_even_when_page_empty():
    calls = []
    def transport(url, params, timeout):
        calls.append(dict(params))
        if len(calls) == 1:
            return []
        return [row(BASE + 120_000), row(BASE + 180_000)]
    result = call(end_time_ms=BASE + 180_000, as_of_ms=BASE + 300_000, limit=2, transport=transport)
    assert result.request is not None
    assert result.pages == 2 and result.accepted_rows == 2
    assert calls[1]["start"] == BASE + 120_000


def test_bitfinex_maps_supported_intervals():
    expected = {
        "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
        "1h": "1h", "3h": "3h", "6h": "6h", "12h": "12h",
        "1d": "1D", "1w": "1W", "14d": "14D",
    }
    durations = {
        "1m": 60_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000,
        "1h": 3_600_000, "3h": 10_800_000, "6h": 21_600_000,
        "12h": 43_200_000, "1d": 86_400_000, "1w": 604_800_000,
        "14d": 1_209_600_000,
    }
    for tf, interval in expected.items():
        seen = []
        duration = durations[tf]
        result = call(
            timeframe=tf, end_time_ms=BASE + duration,
            as_of_ms=BASE + duration * 2,
            transport=lambda url, params, timeout: (
                seen.append(url) or [row(BASE), row(BASE + duration)]
            ),
        )
        assert result.request is not None
        assert f"trade:{interval}:tBTCUSD" in seen[0]


def test_bitfinex_rejects_funding_and_derivative_symbols_and_bad_intervals():
    assert call(symbol="fUSD").errors == ("BITFINEX_SPOT_SYMBOL_FORMAT_INVALID",)
    assert call(symbol="tBTCF0:USTF0").errors == ("BITFINEX_SPOT_SYMBOL_FORMAT_INVALID",)
    assert call(timeframe="1M").errors == ("BITFINEX_INTERVAL_UNSUPPORTED",)


def test_bitfinex_isolates_malformed_rows_and_rejects_bad_response():
    result = call(transport=lambda *_: [["bad"], row(BASE)])
    assert result.request is not None and result.accepted_rows == 1
    assert any("BITFINEX_ROW_MALFORMED" in warning for warning in result.warnings)
    assert call(transport=lambda *_: {"error": "bad"}).errors == ("BITFINEX_API_ERROR:bad",)
    assert call(transport=lambda *_: {}).errors == ("BITFINEX_RESPONSE_SHAPE_INVALID",)


def test_bitfinex_retries_rate_limit_and_server_errors():
    calls, delays = [], []
    def limited(*_):
        calls.append(1)
        if len(calls) == 1:
            raise BitfinexProviderError("limited", status_code=429, retry_after="3")
        return [row(BASE)]
    result = call(transport=limited, sleep=delays.append)
    assert result.request is not None and len(calls) == 2
    assert 3 in delays


def test_bitfinex_network_retry_is_bounded_and_client_error_not_retried():
    calls = []
    def offline(*_):
        calls.append(1)
        raise BitfinexProviderError("offline")
    result = call(transport=offline, max_retries=1)
    assert result.request is None and len(calls) == 2
    calls.clear()
    def client(*_):
        calls.append(1)
        raise BitfinexProviderError("bad request", status_code=400)
    result = call(transport=client)
    assert result.request is None and len(calls) == 1


def test_bitfinex_cutoff_excludes_incomplete_candles():
    result = call(end_time_ms=BASE + 60_000, as_of_ms=BASE + 30_000,
                  transport=lambda *_: [row(BASE), row(BASE + 60_000)])
    assert result.request is None
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors


def test_bitfinex_empty_history_does_not_fabricate_data():
    result = call(transport=lambda *_: [])
    assert result.request is None and result.errors == ("NO_ADAPTABLE_ROWS",)


def test_bitfinex_validates_limits_windows_and_max_pages():
    assert call(limit=10_001).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(max_pages=0).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(end_time_ms=BASE - 1).errors == ("TIME_WINDOW_INVALID",)
    result = call(end_time_ms=BASE + 300 * 60_000, limit=2, max_pages=1, transport=lambda *_: [row(BASE), row(BASE + 60_000)])
    assert result.request is None
    assert result.errors == ("BITFINEX_MAX_PAGES_REACHED",)



def test_bitfinex_json_rate_limit_retries_are_bounded():
    calls, delays = [], []
    def limited(*_):
        calls.append(1)
        if len(calls) <= 2:
            return {"error": "ERR_RATE_LIMIT"}
        return [row(BASE)]
    result = call(transport=limited, max_retries=2, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 3
    assert any(delay >= 2 for delay in delays)
