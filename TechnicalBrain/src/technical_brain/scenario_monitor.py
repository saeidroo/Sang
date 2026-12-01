"""Historical scenario outcome monitor; never infers intrabar event ordering."""

from dataclasses import dataclass
from enum import Enum

from .contracts import AnalysisRequest, Direction, EngineStatus
from .scenario import TechnicalScenario
from .validation import prepare_request


class ScenarioState(str, Enum):
    ACTIVE = "ACTIVE"
    INVALIDATED = "INVALIDATED"
    TARGET_REACHED = "TARGET_REACHED"
    EXPIRED = "EXPIRED"
    AMBIGUOUS = "AMBIGUOUS"


@dataclass(frozen=True)
class ScenarioMonitorResult:
    status: EngineStatus
    state: ScenarioState
    bars_checked: int
    resolved_at_ms: int | None = None
    reason: str | None = None
    warnings: tuple[str, ...] = ()


class ScenarioMonitor:
    """Evaluate only closed candles strictly after scenario creation."""

    def __init__(self, max_bars: int = 48):
        if isinstance(max_bars, bool) or not isinstance(max_bars, int):
            raise TypeError("max_bars_must_be_integer")
        if not 1 <= max_bars <= 100000:
            raise ValueError("max_bars_out_of_range")
        self.max_bars = max_bars

    def evaluate(
        self,
        scenario: TechnicalScenario,
        request: AnalysisRequest,
    ) -> ScenarioMonitorResult:
        prepared, report = prepare_request(request)
        if prepared is None or not report.valid:
            return ScenarioMonitorResult(
                EngineStatus.ERROR, ScenarioState.ACTIVE, 0,
                reason="INVALID_MONITOR_REQUEST",
                warnings=report.warnings + report.errors,
            )
        if prepared.symbol != scenario.symbol or prepared.timeframe != scenario.timeframe:
            return ScenarioMonitorResult(
                EngineStatus.ERROR, ScenarioState.ACTIVE, 0,
                reason="SCENARIO_MARKET_IDENTITY_MISMATCH",
                warnings=report.warnings,
            )
        if (
            isinstance(scenario.created_at_ms, bool)
            or not isinstance(scenario.created_at_ms, int)
            or scenario.created_at_ms <= 0
            or scenario.direction not in (Direction.LONG, Direction.SHORT)
        ):
            return ScenarioMonitorResult(
                EngineStatus.ERROR, ScenarioState.ACTIVE, 0,
                reason="SCENARIO_METADATA_INVALID",
                warnings=report.warnings,
            )

        post_creation = tuple(
            candle for candle in prepared.candles
            if candle.close_time_ms > scenario.created_at_ms
        )
        if not post_creation:
            return ScenarioMonitorResult(
                EngineStatus.VALID, ScenarioState.ACTIVE, 0,
                reason="NO_POST_CREATION_CANDLES",
                warnings=report.warnings,
            )

        window = post_creation[:self.max_bars]
        for index, candle in enumerate(window, start=1):
            if scenario.direction == Direction.LONG:
                invalidated = candle.low <= scenario.invalidation_price
                target_hit = (
                    scenario.target_reference is not None
                    and candle.high >= scenario.target_reference
                )
            else:
                invalidated = candle.high >= scenario.invalidation_price
                target_hit = (
                    scenario.target_reference is not None
                    and candle.low <= scenario.target_reference
                )

            if invalidated and target_hit:
                return ScenarioMonitorResult(
                    EngineStatus.VALID, ScenarioState.AMBIGUOUS, index,
                    candle.close_time_ms,
                    "TARGET_AND_INVALIDATION_TOUCHED_IN_SAME_CANDLE",
                    report.warnings,
                )
            if invalidated:
                return ScenarioMonitorResult(
                    EngineStatus.VALID, ScenarioState.INVALIDATED, index,
                    candle.close_time_ms, "STRUCTURAL_INVALIDATION_TOUCHED",
                    report.warnings,
                )
            if target_hit:
                return ScenarioMonitorResult(
                    EngineStatus.VALID, ScenarioState.TARGET_REACHED, index,
                    candle.close_time_ms, "TARGET_LEVEL_TOUCHED",
                    report.warnings,
                )

        if len(post_creation) >= self.max_bars:
            expiry_candle = window[-1]
            return ScenarioMonitorResult(
                EngineStatus.VALID, ScenarioState.EXPIRED, len(window),
                expiry_candle.close_time_ms, "MAXIMUM_MONITORING_BARS_REACHED",
                report.warnings,
            )

        return ScenarioMonitorResult(
            EngineStatus.VALID, ScenarioState.ACTIVE, len(window),
            window[-1].close_time_ms, "NO_LEVEL_TOUCHED_YET",
            report.warnings,
        )
