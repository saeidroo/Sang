"""Causal Ichimoku features with partial evidence during warm-up."""

from dataclasses import dataclass
from math import isfinite

from ..contracts import AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence
from ..validation import validate_request


@dataclass(frozen=True)
class IchimokuAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    tenkan: float | None = None
    kijun: float | None = None
    visible_span_a: float | None = None
    visible_span_b: float | None = None
    available_components: tuple[str, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class IchimokuEngine:
    """Use only values visible at the current candle; missing components do not block others."""

    VERSION = "0.1.0"

    def __init__(
        self,
        tenkan_period: int = 9,
        kijun_period: int = 26,
        senkou_b_period: int = 52,
        displacement: int = 26,
    ):
        for name, value in (
            ("tenkan_period", tenkan_period),
            ("kijun_period", kijun_period),
            ("senkou_b_period", senkou_b_period),
            ("displacement", displacement),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > 10000:
                raise ValueError(f"{name}_out_of_range")
        if tenkan_period >= kijun_period or kijun_period > senkou_b_period:
            raise ValueError("ichimoku_periods_must_be_ordered")
        self.tenkan_period = tenkan_period
        self.kijun_period = kijun_period
        self.senkou_b_period = senkou_b_period
        self.displacement = displacement

    @staticmethod
    def _midpoint(highs: list[float], lows: list[float], end: int, period: int) -> float | None:
        start = end - period + 1
        if start < 0:
            return None
        return (max(highs[start:end + 1]) + min(lows[start:end + 1])) / 2.0

    def analyze(self, request: AnalysisRequest) -> IchimokuAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)

        candles = request.candles
        last = len(candles) - 1
        if candles[last].close_time_ms > request.as_of_ms:
            return self._abstain("LATEST_CANDLE_AFTER_AS_OF", validation.warnings)
        highs = [c.high for c in candles]
        lows = [c.low for c in candles]
        closes = [c.close for c in candles]

        tenkan = self._midpoint(highs, lows, last, self.tenkan_period)
        kijun = self._midpoint(highs, lows, last, self.kijun_period)
        components: list[tuple[str, float, str]] = []
        evidence: list[Evidence] = []
        warnings = list(validation.warnings)

        # Tenkan/Kijun relationship is independently useful before the cloud warms up.
        if tenkan is not None and kijun is not None:
            signal = 1.0 if tenkan > kijun else -1.0 if tenkan < kijun else 0.0
            components.append(("tenkan_kijun", signal, "TENKAN_ABOVE_KIJUN" if signal > 0 else "TENKAN_BELOW_KIJUN" if signal < 0 else "TENKAN_EQUALS_KIJUN"))

        cloud_index = last - self.displacement
        span_a = span_b = None
        if cloud_index >= 0:
            historical_tenkan = self._midpoint(highs, lows, cloud_index, self.tenkan_period)
            historical_kijun = self._midpoint(highs, lows, cloud_index, self.kijun_period)
            if historical_tenkan is not None and historical_kijun is not None:
                span_a = (historical_tenkan + historical_kijun) / 2.0
            span_b = self._midpoint(highs, lows, cloud_index, self.senkou_b_period)

        # Visible cloud is the span calculated displacement candles earlier,
        # not today's projected span; this prevents forward-shift look-ahead.
        if span_a is not None and span_b is not None:
            cloud_top, cloud_bottom = max(span_a, span_b), min(span_a, span_b)
            if closes[last] > cloud_top:
                signal, code = 1.0, "PRICE_ABOVE_KUMO"
            elif closes[last] < cloud_bottom:
                signal, code = -1.0, "PRICE_BELOW_KUMO"
            else:
                signal, code = 0.0, "PRICE_INSIDE_KUMO"
            components.append(("price_cloud", signal, code))
            cloud_signal = 1.0 if span_a > span_b else -1.0 if span_a < span_b else 0.0
            components.append((
                "cloud_polarity", cloud_signal,
                "BULLISH_KUMO" if cloud_signal > 0 else "BEARISH_KUMO" if cloud_signal < 0 else "NEUTRAL_KUMO",
            ))
        else:
            warnings.append("ICHIMOKU_CLOUD_WARMUP_INCOMPLETE")

        # Chikou is current close compared with the price range displacement bars ago.
        if cloud_index >= 0:
            if closes[last] > highs[cloud_index]:
                signal, code = 1.0, "CHIKOU_ABOVE_PAST_PRICE"
            elif closes[last] < lows[cloud_index]:
                signal, code = -1.0, "CHIKOU_BELOW_PAST_PRICE"
            else:
                signal, code = 0.0, "CHIKOU_WITHIN_PAST_RANGE"
            components.append(("chikou", signal, code))
        else:
            warnings.append("ICHIMOKU_CHIKOU_WARMUP_INCOMPLETE")

        if not components:
            return self._abstain("ICHIMOKU_WARMUP_INCOMPLETE", tuple(dict.fromkeys(warnings)))

        for name, signal, code in components:
            evidence.append(Evidence(
                code=code,
                description=f"Ichimoku {name.replace('_', ' ')} component",
                direction="LONG" if signal > 0 else "SHORT" if signal < 0 else "NEUTRAL",
                strength=abs(signal),
                group="ichimoku",
                metadata={"component": name, "signal": signal},
            ))

        # Fixed four-component denominator prevents partial warm-up from
        # exaggerating confidence; unavailable components contribute no vote.
        balance = sum(signal for _, signal, _ in components)
        directional = max(-5.0, min(5.0, 5.0 * balance / 4.0))
        long_strength = max(0.0, min(10.0, 5.0 + directional))
        short_strength = max(0.0, min(10.0, 5.0 - directional))
        direction = Direction.LONG if directional > 0.05 else Direction.SHORT if directional < -0.05 else Direction.NEUTRAL
        if len(components) < 4:
            warnings.append(f"ICHIMOKU_PARTIAL_COMPONENTS:{len(components)}/4")

        values = (tenkan, kijun, span_a, span_b)
        if not all(value is None or isfinite(value) for value in values):
            return self._error(("NON_FINITE_ICHIMOKU_VALUE",), tuple(dict.fromkeys(warnings)))

        return IchimokuAnalysis(
            status=EngineStatus.VALID,
            direction=direction,
            long_strength=round(long_strength, 4),
            short_strength=round(short_strength, 4),
            tenkan=tenkan,
            kijun=kijun,
            visible_span_a=span_a,
            visible_span_b=span_b,
            available_components=tuple(name for name, _, _ in components),
            evidence=tuple(evidence),
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="ichimoku", version=self.VERSION, status=result.status,
            long_strength=result.long_strength, short_strength=result.short_strength,
            evidence=result.evidence, abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors, warnings=()):
        return IchimokuAnalysis(EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, errors=errors, warnings=warnings)

    @staticmethod
    def _abstain(reason, warnings=()):
        return IchimokuAnalysis(EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None, abstain_reason=reason, warnings=warnings)
