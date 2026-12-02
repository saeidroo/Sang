"""Causal BOS/CHOCH detection from confirmed swing levels."""

from dataclasses import dataclass
import re
from math import isfinite

from ..contracts import (
    AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence,
)
from ..validation import validate_request
from .context import FeatureContext, build_feature_context
from .market_structure import MarketStructureAnalysis, MarketStructureEngine

from .swing import SwingDetection, SwingEngine, SwingPoint


def _timeframe_interval_ms(timeframe: str) -> int | None:
    match = re.fullmatch(r"([1-9][0-9]*)(s|m|h|d|w)", timeframe)
    if not match:
        return None
    amount = int(match.group(1))
    unit_ms = {"s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}
    return amount * unit_ms[match.group(2)]


@dataclass(frozen=True)
class StructureBreak:
    event_type: str
    direction: Direction
    level_kind: str
    level_price: float
    break_close: float
    swing_index: int
    swing_confirmed_at_ms: int
    break_index: int
    break_at_ms: int
    prior_bias: Direction
    buffer_atr: float | None


@dataclass(frozen=True)
class BreakAnalysis:
    status: EngineStatus
    events: tuple[StructureBreak, ...]
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class BOSCHOCHEngine:
    """Detect first close-confirmed break after a swing's confirmation.

    A break aligned with the latest non-neutral structure label is BOS;
    a break against it is CHOCH. Without a prior directional structure label,
    the event is reported as BREAKOUT rather than guessing BOS/CHOCH.
    """

    VERSION = "0.1.0"

    def __init__(
        self,
        *,
        left_bars: int = 3,
        right_bars: int = 3,
        atr_period: int = 14,
        breakout_buffer_atr: float = 0.05,
    ):
        if isinstance(atr_period, bool) or not isinstance(atr_period, int):
            raise TypeError("atr_period_must_be_integer")
        if atr_period < 1 or atr_period > 10000:
            raise ValueError("atr_period_out_of_range")
        if (
            isinstance(breakout_buffer_atr, bool)
            or not isinstance(breakout_buffer_atr, (int, float))
            or not isfinite(breakout_buffer_atr)
            or breakout_buffer_atr < 0
        ):
            raise ValueError("breakout_buffer_atr_must_be_non_negative")
        self.swing_engine = SwingEngine(left_bars, right_bars)
        self.market_structure_engine = MarketStructureEngine(
            left_bars=left_bars,
            right_bars=right_bars,
            atr_period=atr_period,
        )
        self.atr_period = atr_period
        self.breakout_buffer_atr = float(breakout_buffer_atr)

    def analyze(
        self,
        request: AnalysisRequest,
        *,
        swings: SwingDetection | None = None,
        structure: MarketStructureAnalysis | None = None,
        context: FeatureContext | None = None,
    ) -> BreakAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)

        detection = swings or self.swing_engine.analyze(request)
        if detection.status == EngineStatus.ERROR:
            return self._error(detection.errors, detection.warnings)
        if detection.status == EngineStatus.ABSTAIN:
            return self._abstain(
                detection.abstain_reason or "SWING_ENGINE_ABSTAINED",
                detection.warnings,
            )

        features = context or build_feature_context(
            request,
            atr_period=self.atr_period,
        )
        if features.status == EngineStatus.ERROR:
            return self._error(features.errors, features.warnings)
        expected_timestamps = tuple(candle.close_time_ms for candle in request.candles)
        if len(features.atr_fraction) != len(request.candles):
            return self._error(("FEATURE_CONTEXT_LENGTH_MISMATCH",), features.warnings)
        if features.timestamps_ms != expected_timestamps:
            return self._error(("FEATURE_CONTEXT_TIMESTAMP_MISMATCH",), features.warnings)

        structure_result = structure or self.market_structure_engine.analyze(
            request, swings=detection, context=features,
        )
        if structure_result.status == EngineStatus.ERROR:
            return self._error(structure_result.errors, structure_result.warnings)

        warnings = list(validation.warnings)
        warnings.extend(detection.warnings)
        warnings.extend(features.warnings)
        warnings.extend(structure_result.warnings)

        confirmed = []
        for point in detection.swings:
            # SwingDetection is an injectable dependency. Validate its runtime
            # payload before indexing candles or comparing prices so a malformed
            # point cannot crash the BOS engine or poison valid sibling points.
            valid_indices = (
                isinstance(point.index, int) and not isinstance(point.index, bool)
                and isinstance(point.confirmed_at_index, int)
                and not isinstance(point.confirmed_at_index, bool)
                and 0 <= point.index <= point.confirmed_at_index < len(request.candles)
            )
            valid_timestamps = (
                isinstance(point.formed_at_ms, int)
                and not isinstance(point.formed_at_ms, bool)
                and isinstance(point.confirmed_at_ms, int)
                and not isinstance(point.confirmed_at_ms, bool)
            )
            valid_price = (
                isinstance(point.price, (int, float))
                and not isinstance(point.price, bool)
                and isfinite(point.price)
                and point.price > 0
            )
            if not (
                point.kind in ("HIGH", "LOW")
                and valid_indices
                and valid_timestamps
                and valid_price
                and point.formed_at_ms == request.candles[point.index].close_time_ms
                and point.confirmed_at_ms == request.candles[point.confirmed_at_index].close_time_ms
                and point.confirmed_at_ms <= request.as_of_ms
            ):
                warnings.append("INVALID_SWING_POINT_IGNORED")
                continue
            confirmed.append(point)
        confirmed.sort(key=lambda point: (
            point.confirmed_at_ms, point.confirmed_at_index, point.index, point.kind
        ))

        labels = []
        # An ABSTAIN result carries no usable structure vote. Ignore any
        # stale/injected labels rather than deriving BOS/CHOCH bias from them.
        structure_labels = (
            structure_result.labels
            if structure_result.status == EngineStatus.VALID else ()
        )
        if structure_result.status == EngineStatus.ABSTAIN:
            warnings.append("STRUCTURE_CONTEXT_ABSTAINED_PRIOR_BIAS_UNAVAILABLE")
        for label in structure_labels:
            valid_indices = (
                isinstance(label.pivot_index, int) and not isinstance(label.pivot_index, bool)
                and isinstance(label.confirmed_at_index, int)
                and not isinstance(label.confirmed_at_index, bool)
                and 0 <= label.pivot_index <= label.confirmed_at_index < len(request.candles)
            )
            valid_timestamp = (
                isinstance(label.confirmed_at_ms, int)
                and not isinstance(label.confirmed_at_ms, bool)
            )
            valid_label = (
                label.kind in ("HIGH", "LOW")
                and label.label in ("HH", "HL", "LH", "LL", "EQH", "EQL")
            )
            if not (
                valid_indices
                and valid_timestamp
                and valid_label
                and label.confirmed_at_ms == request.candles[label.confirmed_at_index].close_time_ms
                and label.confirmed_at_ms <= request.as_of_ms
            ):
                warnings.append("INVALID_OR_FUTURE_STRUCTURE_LABEL_IGNORED")
                continue
            labels.append(label)
        labels.sort(
            key=lambda label: (label.confirmed_at_ms, label.confirmed_at_index),
        )
        # Labels confirmed on the same candle form one information batch.
        # Conflicting bullish and bearish labels in that batch must not let
        # tuple/input order arbitrarily choose the prior structure bias.
        label_directions_by_confirmation: dict[int, set[Direction]] = {}
        for label in labels:
            if label.label in ("HH", "HL"):
                label_directions_by_confirmation.setdefault(
                    label.confirmed_at_ms, set()
                ).add(Direction.LONG)
            elif label.label in ("LH", "LL"):
                label_directions_by_confirmation.setdefault(
                    label.confirmed_at_ms, set()
                ).add(Direction.SHORT)

        events: list[StructureBreak] = []
        for swing in confirmed:
            found = None
            interval_ms = _timeframe_interval_ms(request.timeframe)
            for index in range(swing.confirmed_at_index + 1, len(request.candles)):
                previous_candle = request.candles[index - 1]
                candle = request.candles[index]
                if (
                    interval_ms is not None
                    and candle.open_time_ms - previous_candle.open_time_ms != interval_ms
                ):
                    warnings.append("BOS_AFTER_DATA_GAP_UNVERIFIABLE")
                    break
                atr_fraction = features.atr_fraction[index]
                valid_atr_fraction = (
                    isinstance(atr_fraction, (int, float))
                    and not isinstance(atr_fraction, bool)
                    and isfinite(atr_fraction)
                    and atr_fraction > 0
                )
                atr_value = (
                    atr_fraction * candle.close
                    if valid_atr_fraction else None
                )
                if atr_value is None or not isfinite(atr_value) or atr_value <= 0:
                    buffer = 0.0
                    buffer_atr = None
                    warnings.append("ATR_UNAVAILABLE_EXACT_BREAK_COMPARISON")
                else:
                    buffer = atr_value * self.breakout_buffer_atr
                    buffer_atr = self.breakout_buffer_atr

                broken_up = swing.kind == "HIGH" and candle.close > swing.price + buffer
                broken_down = swing.kind == "LOW" and candle.close < swing.price - buffer
                if not (broken_up or broken_down):
                    continue

                direction = Direction.LONG if broken_up else Direction.SHORT
                prior_bias = Direction.NEUTRAL
                for confirmed_at_ms in sorted(label_directions_by_confirmation):
                    if confirmed_at_ms >= candle.close_time_ms:
                        break
                    directions = label_directions_by_confirmation[confirmed_at_ms]
                    if len(directions) == 1:
                        prior_bias = next(iter(directions))
                    elif len(directions) > 1:
                        # The latest simultaneous batch is ambiguous. Keep it
                        # neutral until a later confirmed batch resolves bias.
                        prior_bias = Direction.NEUTRAL

                if prior_bias == Direction.NEUTRAL:
                    event_type = "BREAKOUT"
                elif prior_bias == direction:
                    event_type = "BOS"
                else:
                    event_type = "CHOCH"

                found = StructureBreak(
                    event_type=event_type,
                    direction=direction,
                    level_kind=swing.kind,
                    level_price=swing.price,
                    break_close=candle.close,
                    swing_index=swing.index,
                    swing_confirmed_at_ms=swing.confirmed_at_ms,
                    break_index=index,
                    break_at_ms=candle.close_time_ms,
                    prior_bias=prior_bias,
                    buffer_atr=buffer_atr,
                )
                break

            if found is not None:
                events.append(found)

        # One candle can cross several historical levels at once. Keep only
        # the nearest broken level per direction so one price impulse is not
        # counted repeatedly as independent evidence.
        grouped_events: dict[tuple[int, Direction], StructureBreak] = {}
        for event in events:
            key = (event.break_index, event.direction)
            previous_event = grouped_events.get(key)
            if previous_event is None:
                grouped_events[key] = event
            elif event.direction == Direction.LONG and event.level_price > previous_event.level_price:
                grouped_events[key] = event
            elif event.direction == Direction.SHORT and event.level_price < previous_event.level_price:
                grouped_events[key] = event
        events = sorted(
            grouped_events.values(),
            key=lambda event: (event.break_at_ms, event.break_index, event.level_kind),
        )

        if not events:
            return self._abstain(
                "NO_CONFIRMED_STRUCTURE_BREAK",
                tuple(dict.fromkeys(warnings)),
            )

        bullish = sum(1 for event in events if event.direction == Direction.LONG)
        bearish = sum(1 for event in events if event.direction == Direction.SHORT)
        balance = bullish - bearish
        long_strength = float(max(0, min(10, 5 + balance)))
        short_strength = float(max(0, min(10, 5 - balance)))
        direction = (
            Direction.LONG if balance > 0
            else Direction.SHORT if balance < 0
            else Direction.NEUTRAL
        )

        evidence = tuple(
            Evidence(
                code=event.event_type,
                description=f"{event.direction.value} {event.event_type} of confirmed {event.level_kind.lower()}",
                direction=event.direction.value,
                strength=1.0,
                group="structure_break",
                metadata={
                    "level_price": event.level_price,
                    "break_close": event.break_close,
                    "swing_index": event.swing_index,
                    "swing_confirmed_at_ms": event.swing_confirmed_at_ms,
                    "break_index": event.break_index,
                    "break_at_ms": event.break_at_ms,
                    "prior_bias": event.prior_bias.value,
                    "buffer_atr": event.buffer_atr,
                },
            )
            for event in events
        )
        return BreakAnalysis(
            status=EngineStatus.VALID,
            events=tuple(events),
            direction=direction,
            long_strength=long_strength,
            short_strength=short_strength,
            evidence=evidence,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="bos_choch",
            version=self.VERSION,
            status=result.status,
            long_strength=result.long_strength,
            short_strength=result.short_strength,
            evidence=result.evidence,
            abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors: tuple[str, ...], warnings: tuple[str, ...] = ()) -> BreakAnalysis:
        return BreakAnalysis(
            status=EngineStatus.ERROR,
            events=(),
            direction=Direction.UNAVAILABLE,
            long_strength=None,
            short_strength=None,
            errors=errors,
            warnings=warnings,
        )

    @staticmethod
    def _abstain(reason: str, warnings: tuple[str, ...] = ()) -> BreakAnalysis:
        return BreakAnalysis(
            status=EngineStatus.ABSTAIN,
            events=(),
            direction=Direction.UNAVAILABLE,
            long_strength=None,
            short_strength=None,
            abstain_reason=reason,
            warnings=warnings,
        )
