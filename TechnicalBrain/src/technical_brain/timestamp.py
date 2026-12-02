"""Explicit timestamp normalization to UTC Unix milliseconds.

Naive local datetimes and ambiguous numeric timestamps are rejected. Callers
must supply an offset-aware datetime/ISO-8601 value or an integer with an
explicit unit ("s" or "ms").
"""

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class TimestampResult:
    valid: bool
    epoch_ms: int | None
    error: str | None = None


def normalize_timestamp(value: datetime | str | int, *, numeric_unit: str | None = None) -> TimestampResult:
    """Normalize a timestamp without guessing timezone or numeric units."""
    if isinstance(value, bool):
        return TimestampResult(False, None, "TIMESTAMP_BOOLEAN_NOT_ALLOWED")

    if isinstance(value, int):
        if numeric_unit not in ("s", "ms"):
            return TimestampResult(False, None, "NUMERIC_TIMESTAMP_UNIT_REQUIRED")
        epoch_ms = value * 1000 if numeric_unit == "s" else value
        if epoch_ms <= 0:
            return TimestampResult(False, None, "TIMESTAMP_MUST_BE_POSITIVE")
        return TimestampResult(True, epoch_ms)

    if numeric_unit is not None:
        return TimestampResult(False, None, "NUMERIC_UNIT_ONLY_FOR_INTEGER_TIMESTAMP")

    parsed: datetime
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return TimestampResult(False, None, "TIMESTAMP_STRING_EMPTY")
        if raw.endswith(("Z", "z")):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return TimestampResult(False, None, "TIMESTAMP_ISO8601_INVALID")
    elif isinstance(value, datetime):
        parsed = value
    else:
        return TimestampResult(False, None, "TIMESTAMP_TYPE_UNSUPPORTED")

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return TimestampResult(False, None, "TIMEZONE_OFFSET_REQUIRED")
    if parsed.microsecond % 1000:
        return TimestampResult(False, None, "SUB_MILLISECOND_PRECISION_NOT_SUPPORTED")

    epoch_ms = int(parsed.astimezone(timezone.utc).timestamp() * 1000)
    if epoch_ms <= 0:
        return TimestampResult(False, None, "TIMESTAMP_MUST_BE_POSITIVE")
    return TimestampResult(True, epoch_ms)
