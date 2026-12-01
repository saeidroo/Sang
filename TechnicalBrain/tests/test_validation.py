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
