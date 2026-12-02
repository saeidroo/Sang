import pytest

from technical_brain.adapters.nobitex_smoke import (
    classify_price_scale,
    parse_latest_udf_close,
)


def make_payload():
    return {
        "s": "ok",
        "t": [1_800_000_000, 1_800_000_060],
        "o": [100, 101],
        "h": [102, 103],
        "l": [99, 100],
        "c": [101, 102],
        "v": [1.2, 1.5],
    }


def test_smoke_parser_accepts_valid_latest_closed_minute_candle():
    timestamp, close = parse_latest_udf_close(
        make_payload(), now_s=1_800_000_100
    )
    assert timestamp == 1_800_000_060
    assert close == 102.0


def test_smoke_parser_rejects_no_data_and_invalid_envelope():
    with pytest.raises(RuntimeError, match="UDF_STATUS_no_data"):
        parse_latest_udf_close({"s": "no_data"}, now_s=1_800_000_100)
    with pytest.raises(RuntimeError, match="UDF_ARRAY_MISSING"):
        parse_latest_udf_close({"s": "ok"}, now_s=1_800_000_100)


def test_smoke_parser_rejects_misaligned_or_oversized_arrays():
    bad = make_payload()
    bad["v"].pop()
    with pytest.raises(RuntimeError, match="UDF_ARRAY_LENGTH_MISMATCH"):
        parse_latest_udf_close(bad, now_s=1_800_000_100)
    oversized = make_payload()
    for key in ("t", "o", "h", "l", "c", "v"):
        oversized[key] = [1_800_000_000] * 501
    with pytest.raises(RuntimeError, match="UDF_ROW_COUNT_OUT_OF_RANGE"):
        parse_latest_udf_close(oversized, now_s=1_800_000_100)


@pytest.mark.parametrize(
    ("timestamps", "reason"),
    [
        ([1_800_000_060, 1_800_000_000], "UDF_TIMESTAMPS_NOT_STRICTLY_ASCENDING"),
        ([1_800_000_000, 1_800_000_000], "UDF_TIMESTAMPS_NOT_STRICTLY_ASCENDING"),
        ([1_800_000_000, True], "UDF_TIMESTAMP_INVALID"),
    ],
)
def test_smoke_parser_rejects_invalid_timestamp_sequences(timestamps, reason):
    payload = make_payload()
    payload["t"] = timestamps
    with pytest.raises(RuntimeError, match=reason):
        parse_latest_udf_close(payload, now_s=1_800_000_100)


def test_smoke_parser_rejects_future_and_stale_candles():
    payload = make_payload()
    with pytest.raises(RuntimeError, match="UDF_TIMESTAMP_IN_FUTURE"):
        parse_latest_udf_close(payload, now_s=1_800_000_050)
    with pytest.raises(RuntimeError, match="UDF_LATEST_CANDLE_STALE"):
        parse_latest_udf_close(payload, now_s=1_800_002_000)


def test_smoke_parser_rejects_invalid_ohlc_and_volume():
    payload = make_payload()
    payload["h"][-1] = 100
    with pytest.raises(RuntimeError, match="UDF_OHLC_INCONSISTENT"):
        parse_latest_udf_close(payload, now_s=1_800_000_100)
    payload = make_payload()
    payload["v"][-1] = -1
    with pytest.raises(RuntimeError, match="UDF_VOLUME_INVALID"):
        parse_latest_udf_close(payload, now_s=1_800_000_100)


def test_price_scale_classifier_detects_toman_to_rial_factor_of_ten():
    label, ratio = classify_price_scale(100, 1000)
    assert label == "UDF_TOMAN_ORDERBOOK_RIAL_APPROX_10X"
    assert ratio == 10


def test_price_scale_classifier_accepts_same_scale_and_rejects_ambiguous():
    label, ratio = classify_price_scale(100, 105)
    assert label == "UDF_AND_ORDERBOOK_SAME_SCALE"
    assert ratio == pytest.approx(1.05)
    with pytest.raises(RuntimeError, match="PRICE_SCALE_UNRESOLVED"):
        classify_price_scale(100, 250)
    with pytest.raises(RuntimeError, match="PRICE_SCALE_INPUT_INVALID"):
        classify_price_scale(0, 1)
