from datetime import datetime, timezone, timedelta

import pytest

from technical_brain.timestamp import normalize_timestamp


def test_iso_utc_z_is_normalized_to_epoch_milliseconds():
    result = normalize_timestamp("2026-12-01T12:00:00.000Z")
    assert result.valid
    assert result.epoch_ms == 1796126400000


def test_iso_offset_is_converted_to_same_utc_instant():
    utc = normalize_timestamp("2026-12-01T12:00:00+00:00")
    offset = normalize_timestamp("2026-12-01T17:30:00+05:30")
    assert utc.valid and offset.valid
    assert utc.epoch_ms == offset.epoch_ms


def test_aware_datetime_is_normalized_to_utc():
    value = datetime(2026, 12, 1, 17, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    result = normalize_timestamp(value)
    assert result.valid
    assert result.epoch_ms == 1796126400000


def test_naive_datetime_is_rejected_not_assumed_local_or_utc():
    result = normalize_timestamp(datetime(2026, 12, 1, 12, 0))
    assert not result.valid
    assert result.error == "TIMEZONE_OFFSET_REQUIRED"


def test_iso_without_timezone_is_rejected():
    result = normalize_timestamp("2026-12-01T12:00:00")
    assert not result.valid
    assert result.error == "TIMEZONE_OFFSET_REQUIRED"


@pytest.mark.parametrize("unit,value,expected", [
    ("s", 1796126400, 1796126400000),
    ("ms", 1796126400000, 1796126400000),
])
def test_numeric_timestamp_requires_explicit_unit(unit, value, expected):
    result = normalize_timestamp(value, numeric_unit=unit)
    assert result.valid
    assert result.epoch_ms == expected


def test_numeric_timestamp_without_unit_is_rejected():
    result = normalize_timestamp(1796126400)
    assert not result.valid
    assert result.error == "NUMERIC_TIMESTAMP_UNIT_REQUIRED"


def test_boolean_is_not_accepted_as_integer_timestamp():
    result = normalize_timestamp(True, numeric_unit="s")
    assert not result.valid
    assert result.error == "TIMESTAMP_BOOLEAN_NOT_ALLOWED"


def test_numeric_unit_cannot_be_applied_to_iso_string():
    result = normalize_timestamp("2026-12-01T12:00:00Z", numeric_unit="s")
    assert not result.valid
    assert result.error == "NUMERIC_UNIT_ONLY_FOR_INTEGER_TIMESTAMP"


def test_invalid_iso_string_is_rejected():
    result = normalize_timestamp("not-a-date")
    assert not result.valid
    assert result.error == "TIMESTAMP_ISO8601_INVALID"


def test_sub_millisecond_precision_is_rejected_instead_of_truncated():
    result = normalize_timestamp("2026-12-01T12:00:00.000001Z")
    assert not result.valid
    assert result.error == "SUB_MILLISECOND_PRECISION_NOT_SUPPORTED"


@pytest.mark.parametrize("value", [0, -1])
def test_non_positive_epoch_is_rejected(value):
    result = normalize_timestamp(value, numeric_unit="ms")
    assert not result.valid
    assert result.error == "TIMESTAMP_MUST_BE_POSITIVE"


def test_empty_timestamp_string_is_rejected():
    result = normalize_timestamp(" ")
    assert not result.valid
    assert result.error == "TIMESTAMP_STRING_EMPTY"


def test_unsupported_timestamp_type_is_rejected():
    result = normalize_timestamp(12.5)
    assert not result.valid
    assert result.error == "TIMESTAMP_TYPE_UNSUPPORTED"
