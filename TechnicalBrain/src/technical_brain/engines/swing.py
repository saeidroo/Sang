"""Causal swing-point detection with explicit confirmation timestamps.

A pivot is only emitted after all right-side confirmation candles are closed
and included in the request snapshot. This module detects structure points;
it does not assign a directional trading score by itself.
"""

from dataclasses import dataclass

from ..contracts import AnalysisRequest, EngineStatus
from ..validation import validate_request


@dataclass(frozen=True)
class SwingPoint:
    index: int
    price: float
    kind: str
    formed_at_ms: int
    confirmed_at_index: int
    confirmed_at_ms: int


@dataclass(frozen=True)
class SwingDetection:
    status: EngineStatus
    swings: tuple[SwingPoint, ...]
    required_candles: int
    available_candles: int
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class SwingEngine:
    """Find strict local highs/lows without exposing unconfirmed pivots."""

    VERSION = "0.1.0"

    def __init__(self, left_bars: int = 3, right_bars: int = 3):
        if isinstance(left_bars, bool) or not isinstance(left_bars, int):
            raise TypeError("left_bars_must_be_integer")
        if isinstance(right_bars, bool) or not isinstance(right_bars, int):
            raise TypeError("right_bars_must_be_integer")
        if left_bars < 1 or right_bars < 1:
            raise ValueError("left_and_right_bars_must_be_at_least_1")
        if left_bars > 1000 or right_bars > 1000:
            raise ValueError("left_or_right_bars_exceeds_safe_limit")
        self.left_bars = left_bars
        self.right_bars = right_bars

    @property
    def required_candles(self) -> int:
        return self.left_bars + self.right_bars + 1

    def analyze(self, request: AnalysisRequest) -> SwingDetection:
        validation = validate_request(request)
        if not validation.valid:
            return SwingDetection(
                status=EngineStatus.ERROR,
                swings=(),
                required_candles=self.required_candles,
                available_candles=validation.candle_count,
                errors=validation.errors,
                warnings=validation.warnings,
            )

        candles = request.candles
        if len(candles) < self.required_candles:
            return SwingDetection(
                status=EngineStatus.ABSTAIN,
                swings=(),
                required_candles=self.required_candles,
                available_candles=len(candles),
                abstain_reason="INSUFFICIENT_RIGHT_AND_LEFT_CONTEXT",
                warnings=validation.warnings,
            )

        detected: list[SwingPoint] = []
        first_index = self.left_bars
        stop_index = len(candles) - self.right_bars

        for pivot_index in range(first_index, stop_index):
            left = pivot_index - self.left_bars
            right = pivot_index + self.right_bars
            window = candles[left : right + 1]
            pivot = candles[pivot_index]

            # Strict extrema: equal highs/lows are deliberately not pivots.
            is_high = all(
                pivot.high > other.high
                for offset, other in enumerate(window)
                if left + offset != pivot_index
            )
            is_low = all(
                pivot.low < other.low
                for offset, other in enumerate(window)
                if left + offset != pivot_index
            )

            confirming_candle = candles[right]
            if is_high:
                detected.append(
                    SwingPoint(
                        index=pivot_index,
                        price=pivot.high,
                        kind="HIGH",
                        formed_at_ms=pivot.close_time_ms,
                        confirmed_at_index=right,
                        confirmed_at_ms=confirming_candle.close_time_ms,
                    )
                )
            if is_low:
                detected.append(
                    SwingPoint(
                        index=pivot_index,
                        price=pivot.low,
                        kind="LOW",
                        formed_at_ms=pivot.close_time_ms,
                        confirmed_at_index=right,
                        confirmed_at_ms=confirming_candle.close_time_ms,
                    )
                )

        detected.sort(
            key=lambda point: (
                point.confirmed_at_index,
                point.index,
                point.kind,
            )
        )
        return SwingDetection(
            status=EngineStatus.VALID,
            swings=tuple(detected),
            required_candles=self.required_candles,
            available_candles=len(candles),
            warnings=validation.warnings,
        )
