import pytest

from technical_brain.contracts import AnalysisRequest, Candle
from technical_brain.validation import validate_request


def sample_candles():
    return (
        Candle(1000, 1999, 10, 12, 9, 11, 100),
        Candle(2000, 2999, 11, 13, 10, 12, 120),
    )


def test_valid_closed_candles_pass():
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 3000, sample_candles()))
    assert report.valid


def test_future_candle_is_rejected():
    candles = sample_candles() + (Candle(3000, 3999, 12, 14, 11, 13, 90),)
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 3500, candles))
    assert not report.valid
    assert "CANDLE_2_FUTURE_OR_OPEN_CANDLE" in report.errors


def test_duplicate_timestamp_is_rejected():
    candles = (sample_candles()[0], sample_candles()[0])
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 3000, candles))
    assert "CANDLE_1_DUPLICATE_TIMESTAMP" in report.errors


def test_inconsistent_ohlc_is_rejected():
    candles = (Candle(1000, 1999, 10, 10.5, 9, 11, 10),)
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 2000, candles))
    assert "CANDLE_0_HIGH_INCONSISTENT" in report.errors


def test_boolean_ohlcv_is_rejected_as_non_numeric():
    bad = (Candle(1000, 1999, 10, 12, 9, 11, True),)
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 2000, bad))
    assert "CANDLE_0_NON_NUMERIC" in report.errors


def test_non_positive_prices_are_rejected():
    bad = (Candle(1000, 1999, 0, 12, 0, 11, 10),)
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 2000, bad))
    assert "CANDLE_0_NON_POSITIVE_PRICE" in report.errors


def test_close_time_must_be_monotonic():
    candles = (
        Candle(1000, 2500, 10, 12, 9, 11, 100),
        Candle(2000, 2400, 11, 13, 10, 12, 120),
    )
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 3000, candles))
    assert "CANDLE_1_CLOSE_TIME_OUT_OF_ORDER" in report.errors


def test_overlapping_candles_are_rejected():
    candles = (
        Candle(1000, 2200, 10, 12, 9, 11, 100),
        Candle(2000, 2999, 11, 13, 10, 12, 120),
    )
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 3000, candles))
    assert "CANDLE_1_CANDLES_OVERLAP" in report.errors


@pytest.mark.parametrize("open_time", [True, 1000.5])
def test_timestamp_boolean_and_float_are_rejected(open_time):
    bad = (Candle(open_time, 1999, 10, 12, 9, 11, 10),)
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 2000, bad))
    assert "CANDLE_0_TIMESTAMP_NON_INTEGER" in report.errors


def test_candle_missing_required_fields_is_rejected():
    class IncompleteCandle:
        open_time_ms = 1000

    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 2000, (IncompleteCandle(),)))
    assert "CANDLE_0_INVALID_OBJECT" in report.errors


def test_boolean_as_of_is_rejected():
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", True, sample_candles()))
    assert "AS_OF_INVALID" in report.errors


def test_bad_minimum_candle_contract_is_rejected():
    report = validate_request(AnalysisRequest("SOLUSDT", "1h", 3000, sample_candles()), min_candles=0)
    assert "MIN_CANDLES_INVALID" in report.errors


def test_exact_timeframe_spacing_has_no_gap_warning():
    candles = (
        Candle(0, 59999, 10, 12, 9, 11, 100),
        Candle(60000, 119999, 11, 13, 10, 12, 120),
    )
    report = validate_request(AnalysisRequest("SOLUSDT", "1m", 120000, candles))
    assert report.valid
    assert report.warnings == ()


def test_missing_candle_is_reported_as_warning_not_silently_hidden():
    candles = (
        Candle(0, 59999, 10, 12, 9, 11, 100),
        Candle(120000, 179999, 11, 13, 10, 12, 120),
    )
    report = validate_request(AnalysisRequest("SOLUSDT", "1m", 180000, candles))
    assert report.valid
    assert "CANDLE_1_GAP_DETECTED:1" in report.warnings


def test_irregular_timeframe_spacing_is_reported():
    candles = (
        Candle(0, 9999, 10, 12, 9, 11, 100),
        Candle(30000, 39999, 11, 13, 10, 12, 120),
    )
    report = validate_request(AnalysisRequest("SOLUSDT", "1m", 40000, candles))
    assert "CANDLE_1_INTERVAL_SHORTER_THAN_TIMEFRAME" in report.warnings


def test_calendar_month_timeframe_is_explicitly_unsupported_for_gap_check():
    candles = (
        Candle(0, 1000, 10, 12, 9, 11, 100),
        Candle(2000, 3000, 11, 13, 10, 12, 120),
    )
    report = validate_request(AnalysisRequest("SOLUSDT", "1M", 4000, candles))
    assert "TIMEFRAME_GAP_CHECK_UNSUPPORTED" in report.warnings
