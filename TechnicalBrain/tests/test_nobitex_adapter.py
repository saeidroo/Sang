from technical_brain.adapters.nobitex import (
    NobitexProviderError,
    fetch_nobitex_spot_ohlcv,
)

BASE = 1_704_067_200  # Unix seconds: 2024-01-01T00:00:00Z


def payload(times, *, opens=None, highs=None, lows=None, closes=None, volumes=None):
    n = len(times)
    return {
        "s": "ok",
        "t": list(times),
        "o": list(opens or ["10"] * n),
        "h": list(highs or ["12"] * n),
        "l": list(lows or ["9"] * n),
        "c": list(closes or ["11"] * n),
        "v": list(volumes or ["100"] * n),
    }


def call(**kw):
    args = dict(
        symbol="BTCIRT", timeframe="1m",
        start_time_ms=BASE * 1000,
        end_time_ms=(BASE + 120) * 1000,
        as_of_ms=(BASE + 240) * 1000,
        transport=lambda *_: payload([BASE, BASE + 60, BASE + 120]),
        sleep=lambda _: None,
    )
    args.update(kw)
    return fetch_nobitex_spot_ohlcv(**args)


def test_nobitex_maps_udf_parallel_arrays_and_second_timestamps():
    calls = []
    def transport(url, params, timeout):
        calls.append((url, dict(params), timeout))
        return payload([BASE + 60, BASE])
    result = call(transport=transport)
    assert result.request is not None
    assert (result.provider, result.market_type, result.symbol) == ("nobitex", "spot", "BTCIRT")
    assert result.price_unit == "TOMAN"
    assert result.volume_unit == "BASE_ASSET"
    assert "NOBITEX_IRT_UDF_PRICE_UNIT_TOMAN_ORDERBOOK_RIAL_10X_LIVE_VERIFIED" in result.warnings
    assert result.received_rows == result.accepted_rows == 2
    first = result.request.candles[0]
    assert (first.open, first.high, first.low, first.close, first.volume) == (10, 12, 9, 11, 100)
    assert first.open_time_ms == BASE * 1000
    assert first.close_time_ms == (BASE + 59) * 1000 + 999
    assert calls[0][0] == "https://apiv2.nobitex.ir/market/udf/history"
    assert calls[0][1] == {
        "symbol": "BTCIRT", "resolution": "1", "from": BASE,
        "to": BASE + 120, "page": 1,
    }


def test_nobitex_maps_supported_resolutions():
    expected = {
        "1m": "1", "5m": "5", "15m": "15", "30m": "30",
        "1h": "60", "3h": "180", "4h": "240", "6h": "360",
        "12h": "720", "1d": "D", "2d": "2D", "3d": "3D",
    }
    for timeframe, resolution in expected.items():
        seen = []
        result = call(
            timeframe=timeframe,
            as_of_ms=BASE * 1000 + 300_000_000,
            transport=lambda url, params, timeout: (
                seen.append(dict(params)) or payload([BASE])
            ),
        )
        assert result.request is not None, (timeframe, result.errors)
        assert seen[0]["resolution"] == resolution
        if timeframe in {"1d", "2d", "3d"}:
            assert "NOBITEX_DAILY_BOUNDARY_TIMEZONE_NOT_EXPLICIT_IN_DOCS" in result.warnings


def test_nobitex_filters_candles_outside_requested_open_time_window():
    result = call(
        start_time_ms=(BASE + 30) * 1000,
        end_time_ms=(BASE + 90) * 1000,
        transport=lambda *_: payload([BASE, BASE + 60, BASE + 120]),
    )
    assert result.request is not None
    assert [c.open_time_ms for c in result.request.candles] == [(BASE + 60) * 1000]
    assert any("NOBITEX_ROW_OUTSIDE_REQUEST_WINDOW" in w for w in result.warnings)


def test_nobitex_pages_full_500_row_responses_until_short_page():
    calls = []
    def transport(url, params, timeout):
        calls.append(dict(params))
        if params["page"] == 1:
            return payload([BASE + i * 60 for i in range(500)])
        return payload([BASE + 500 * 60])
    result = call(
        end_time_ms=(BASE + 500 * 60) * 1000,
        transport=transport,
    )
    assert result.request is not None
    assert result.pages == 2 and result.received_rows == 501
    assert [x["page"] for x in calls] == [1, 2]


def test_nobitex_no_data_is_a_normal_empty_history_response():
    result = call(transport=lambda *_: {"s": "no_data"})
    assert result.request is None
    assert result.errors == ("NO_ADAPTABLE_ROWS",)


def test_nobitex_empty_ok_page_is_handled_without_fabricated_rows():
    result = call(transport=lambda *_: payload([]))
    assert result.request is None
    assert result.errors == ("NO_ADAPTABLE_ROWS",)


def test_nobitex_rejects_bad_symbol_and_unsupported_resolution():
    assert call(symbol="BTC-USDT").errors == ("NOBITEX_SYMBOL_INVALID",)
    assert call(symbol="").errors == ("SYMBOL_EMPTY",)
    assert call(timeframe="2h").errors == ("NOBITEX_INTERVAL_UNSUPPORTED",)


def test_nobitex_rejects_mismatched_response_arrays():
    bad = payload([BASE, BASE + 60])
    bad["v"].pop()
    result = call(transport=lambda *_: bad)
    assert result.request is None
    assert result.errors == ("NOBITEX_RESPONSE_ARRAY_LENGTH_MISMATCH",)


def test_nobitex_rejects_malformed_envelopes_and_api_errors():
    assert call(transport=lambda *_: []).errors == (
        "NOBITEX_RESPONSE_ENVELOPE_INVALID",
    )
    assert call(transport=lambda *_: {"s": "error", "errmsg": "Invalid resolution!"}).errors == (
        "NOBITEX_API_ERROR:error:Invalid resolution!",
    )


def test_nobitex_isolates_bad_row_values_without_discarding_valid_candles():
    result = call(
        transport=lambda *_: payload(
            [BASE, BASE + 60],
            opens=["bad", "10"],
        ),
    )
    assert result.request is not None and result.accepted_rows == 1
    assert any("ROW_0_NON_NUMERIC" in w for w in result.warnings)


def test_nobitex_retries_rate_limit_and_server_errors_with_bounded_backoff():
    calls, delays = [], []
    def limited(*_):
        calls.append(1)
        if len(calls) == 1:
            raise NobitexProviderError("limited", status_code=429, retry_after="1.25")
        return payload([BASE])
    result = call(transport=limited, sleep=delays.append)
    assert result.request is not None
    assert len(calls) == 2 and delays == [1.25]


def test_nobitex_does_not_retry_non_retryable_client_errors():
    calls = []
    def bad(*_):
        calls.append(1)
        raise NobitexProviderError("bad request", status_code=400)
    result = call(transport=bad)
    assert result.request is None and len(calls) == 1


def test_nobitex_cutoff_excludes_open_candles():
    result = call(
        as_of_ms=(BASE + 30) * 1000,
        transport=lambda *_: payload([BASE, BASE + 60]),
    )
    assert result.request is None
    assert "NO_USABLE_CLOSED_CANDLES" in result.errors


def test_nobitex_max_pages_guard_prevents_partial_history():
    result = call(
        end_time_ms=(BASE + 1000 * 60) * 1000,
        limit=2, max_pages=1,
        transport=lambda *_: payload([BASE, BASE + 60]),
    )
    assert result.request is None
    assert result.errors == ("NOBITEX_MAX_PAGES_REACHED",)


def test_nobitex_rejects_invalid_limits_windows_and_timeouts():
    assert call(limit=501).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(max_pages=0).errors == ("REQUEST_LIMITS_INVALID",)
    assert call(end_time_ms=BASE * 1000 - 1).errors == ("TIME_WINDOW_INVALID",)
    assert call(timeout=float("inf")).errors == ("REQUEST_LIMITS_INVALID",)


def test_nobitex_intraday_history_floor_prevents_false_coverage_before_1401():
    before_floor = 1_647_820_799_000
    result = call(
        start_time_ms=before_floor,
        end_time_ms=before_floor + 120_000,
        as_of_ms=before_floor + 300_000,
        transport=lambda *_: payload([BASE]),
    )
    assert result.request is None
    assert result.errors == (
        "NOBITEX_INTRADAY_HISTORY_BEFORE_CONSERVATIVE_1401_FLOOR",
    )


def test_nobitex_daily_history_is_not_subject_to_minute_history_floor():
    before_floor = 1_647_820_799_000
    result = call(
        timeframe="1d",
        start_time_ms=before_floor,
        end_time_ms=before_floor + 86_400_000,
        as_of_ms=before_floor + 3 * 86_400_000,
        transport=lambda *_: payload([before_floor // 1000]),
    )
    assert result.request is not None


def test_nobitex_non_irt_pairs_keep_native_quote_unit_unassumed():
    result = call(
        symbol="BTCUSDT",
        transport=lambda *_: payload([BASE]),
    )
    assert result.request is not None
    assert result.price_unit == "QUOTE_ASSET_NATIVE"
    assert result.volume_unit == "BASE_ASSET"
    assert not any("PRICE_UNIT_TOMAN" in warning for warning in result.warnings)
