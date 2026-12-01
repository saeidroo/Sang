from technical_brain.adapters.standard import adapt_standard_rows


def _row(open_time, close_time, *, open_price="10", high="12", low="9", close="11", volume="100"):
    return {
        "open_time": open_time,
        "close_time": close_time,
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }


def test_iso8601_rows_are_normalized_to_utc_milliseconds():
    rows = (
        _row("2024-01-01T03:30:00+03:30", "2024-01-01T03:30:59.999+03:30"),
        _row("2024-01-01T00:01:00Z", "2024-01-01T00:01:59.999Z"),
    )
    result = adapt_standard_rows(
        symbol="BTCUSDT", timeframe="1m",
        as_of="2024-01-01T00:02:00Z", rows=rows,
    )
    assert result.request is not None
    assert result.accepted_rows == 2
    assert result.request.candles[0].open_time_ms == 1704067200000
    assert result.request.candles[0].close_time_ms == 1704067259999


def test_numeric_timestamps_require_explicit_seconds_or_milliseconds():
    rows = (_row(1704067200, 1704067259),)
    rejected = adapt_standard_rows(
        symbol="BTCUSDT", timeframe="1m", as_of=1704067260, rows=rows,
    )
    assert rejected.request is None
    assert "AS_OF_NUMERIC_TIMESTAMP_UNIT_REQUIRED" in rejected.errors

    accepted = adapt_standard_rows(
        symbol="BTCUSDT", timeframe="1m", as_of=1704067260,
        rows=rows, timestamp_unit="s",
    )
    assert accepted.request is not None
    assert accepted.request.candles[0].open_time_ms == 1704067200000


def test_bad_source_row_is_skipped_without_blocking_valid_rows():
    good = _row("2024-01-01T00:00:00Z", "2024-01-01T00:00:59.999Z")
    bad = _row("2024-01-01T00:01:00Z", "2024-01-01T00:01:59.999Z", high="not-a-number")
    result = adapt_standard_rows(
        symbol="BTCUSDT", timeframe="1m",
        as_of="2024-01-01T00:02:00Z", rows=(good, bad),
    )
    assert result.request is not None
    assert result.accepted_rows == 1
    assert "ROW_1_NON_NUMERIC:high" in result.warnings


def test_open_latest_source_candle_is_filtered_but_closed_history_remains():
    closed = _row("2024-01-01T00:00:00Z", "2024-01-01T00:00:59.999Z")
    forming = _row("2024-01-01T00:01:00Z", "2024-01-01T00:01:59.999Z")
    result = adapt_standard_rows(
        symbol="BTCUSDT", timeframe="1m",
        as_of="2024-01-01T00:01:30Z", rows=(closed, forming),
    )
    assert result.request is not None
    assert result.accepted_rows == 1
    assert "OPEN_OR_FUTURE_CANDLE_EXCLUDED" in result.warnings


def test_naive_datetime_string_is_not_assumed_to_be_utc():
    result = adapt_standard_rows(
        symbol="BTCUSDT", timeframe="1m",
        as_of="2024-01-01T00:02:00Z", rows=(
            _row("2024-01-01T00:00:00", "2024-01-01T00:00:59.999"),
        ),
    )
    assert result.request is None
    assert "ROW_0_TIMESTAMP_INVALID:TIMEZONE_OFFSET_REQUIRED" in result.warnings


def test_numeric_strings_for_ohlcv_are_supported_but_booleans_are_not():
    good = _row("2024-01-01T00:00:00Z", "2024-01-01T00:00:59.999Z")
    bad = _row(
        "2024-01-01T00:01:00Z", "2024-01-01T00:01:59.999Z",
        volume=True,
    )
    result = adapt_standard_rows(
        symbol="BTCUSDT", timeframe="1m",
        as_of="2024-01-01T00:02:00Z", rows=(good, bad),
    )
    assert result.request is not None
    assert result.accepted_rows == 1
    assert result.request.candles[0].open == 10.0
    assert "ROW_1_NON_NUMERIC:volume" in result.warnings


def test_unrepresentably_large_numeric_field_is_skipped_without_crashing():
    good = _row("2024-01-01T00:00:00Z", "2024-01-01T00:00:59.999Z")
    bad = _row(
        "2024-01-01T00:01:00Z", "2024-01-01T00:01:59.999Z",
        volume=10 ** 10000,
    )
    result = adapt_standard_rows(
        symbol="BTCUSDT", timeframe="1m",
        as_of="2024-01-01T00:02:00Z", rows=(good, bad),
    )
    assert result.request is not None
    assert result.accepted_rows == 1
    assert "ROW_1_NON_NUMERIC:volume" in result.warnings
