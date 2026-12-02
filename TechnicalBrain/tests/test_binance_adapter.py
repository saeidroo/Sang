from technical_brain.adapters.binance import (
    BinanceProviderError,
    fetch_binance_spot_ohlcv,
)

BASE = 1_704_067_200_000


def _kline(open_ms, *, close_ms=None, close="11"):
    return [
        open_ms, "10", "12", "9", close, "100",
        close_ms if close_ms is not None else open_ms + 59_999,
        "1000", 12, "50", "500", "0",
    ]


def test_binance_spot_maps_exchange_rows_and_provenance():
    calls = []

    def transport(url, params, timeout):
        calls.append((url, params, timeout))
        return [_kline(BASE), _kline(BASE + 60_000)]

    result = fetch_binance_spot_ohlcv(
        symbol="btcusdt", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 120_000, transport=transport,
    )
    assert result.request is not None
    assert result.provider == "binance"
    assert result.market_type == "spot"
    assert result.symbol == "BTCUSDT"
    assert result.accepted_rows == 2
    assert result.request.candles[0].open_time_ms == BASE
    assert result.request.candles[0].close_time_ms == BASE + 59_999
    assert calls[0][0].endswith("/api/v3/klines")
    assert calls[0][1]["limit"] == 1000


def test_pagination_advances_from_last_open_time_without_duplicates():
    calls = []

    def transport(url, params, timeout):
        calls.append(dict(params))
        if len(calls) == 1:
            return [_kline(BASE), _kline(BASE + 60_000)]
        return [_kline(BASE + 120_000)]

    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 180_000,
        as_of_ms=BASE + 180_000, limit=2, transport=transport,
    )
    assert result.request is not None
    assert result.pages == 2
    assert result.accepted_rows == 3
    assert calls[1]["startTime"] == BASE + 60_001


def test_open_candle_is_excluded_by_as_of_cutoff():
    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE - 60_000, end_time_ms=BASE + 120_000,
        as_of_ms=BASE + 30_000,
        transport=lambda *_: [
            _kline(BASE - 60_000, close_ms=BASE - 1),
            _kline(BASE),
        ],
    )
    assert result.request is not None
    assert result.accepted_rows == 1
    assert result.request.candles[0].open_time_ms == BASE - 60_000
    assert all(c.close_time_ms <= BASE + 30_000 for c in result.request.candles)


def test_rate_limit_is_retried_then_succeeds():
    attempts = []
    delays = []

    def transport(*_):
        attempts.append(1)
        if len(attempts) == 1:
            raise BinanceProviderError("rate limited", status_code=429)
        return [_kline(BASE)]

    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, transport=transport,
        sleep=delays.append, backoff_seconds=0.25,
    )
    assert result.request is not None
    assert len(attempts) == 2
    assert delays == [0.25]


def test_rate_limit_exhaustion_returns_source_error_not_exception():
    def transport(*_):
        raise BinanceProviderError("rate limited", status_code=429)

    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, transport=transport,
        max_retries=1, sleep=lambda _: None,
    )
    assert result.request is None
    assert result.errors[0].startswith("rate limited")


def test_network_failure_is_bounded_and_reported():
    calls = []

    def transport(*_):
        calls.append(1)
        raise BinanceProviderError("BINANCE_NETWORK_ERROR:offline")

    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, transport=transport,
        max_retries=2, sleep=lambda _: None,
    )
    assert result.request is None
    assert len(calls) == 3
    assert "BINANCE_NETWORK_ERROR" in result.errors[0]


def test_malformed_rows_do_not_poison_valid_rows():
    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000,
        transport=lambda *_: [["bad"], _kline(BASE)],
    )
    assert result.request is not None
    assert result.accepted_rows == 1
    assert any("BINANCE_ROW_MALFORMED" in item for item in result.warnings)


def test_non_list_response_is_rejected():
    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000,
        transport=lambda *_: {"error": "bad"},
    )
    assert result.request is None
    assert result.errors == ("BINANCE_RESPONSE_SHAPE_INVALID",)


def test_unsupported_market_interval_and_invalid_window_are_rejected():
    unsupported = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="2M",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, transport=lambda *_: [],
    )
    assert unsupported.errors == ("BINANCE_INTERVAL_UNSUPPORTED",)

    invalid = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE + 1, end_time_ms=BASE,
        as_of_ms=BASE, transport=lambda *_: [],
    )
    assert invalid.errors == ("TIME_WINDOW_INVALID",)



def test_real_transport_timeout_is_retried_and_reported(monkeypatch):
    import technical_brain.adapters.binance as adapter

    calls = []

    def timeout(*_args, **_kwargs):
        calls.append(1)
        raise TimeoutError("timed out")

    monkeypatch.setattr(adapter, "urlopen", timeout)
    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, max_retries=1, sleep=lambda _: None,
    )
    assert result.request is None
    assert len(calls) == 2
    assert "BINANCE_NETWORK_ERROR:TimeoutError" in result.errors[0]


def test_analysis_cutoff_before_requested_window_is_rejected():
    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 120_000,
        as_of_ms=BASE - 1, transport=lambda *_: [],
    )
    assert result.request is None
    assert result.errors == ("AS_OF_BEFORE_WINDOW_START",)


def test_received_row_count_includes_malformed_provider_rows():
    result = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000,
        transport=lambda *_: [["bad"], _kline(BASE)],
    )
    assert result.received_rows == 2
    assert result.accepted_rows == 1


def test_non_finite_retry_timing_parameters_are_rejected():
    import math

    bad_timeout = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, timeout=math.inf,
        transport=lambda *_: [],
    )
    bad_backoff = fetch_binance_spot_ohlcv(
        symbol="BTCUSDT", timeframe="1m",
        start_time_ms=BASE, end_time_ms=BASE + 60_000,
        as_of_ms=BASE + 60_000, backoff_seconds=math.nan,
        transport=lambda *_: [],
    )
    assert bad_timeout.errors == ("REQUEST_LIMITS_INVALID",)
    assert bad_backoff.errors == ("REQUEST_LIMITS_INVALID",)
