"""Historical scenario outcome monitor; never infers intrabar event ordering."""

from dataclasses import dataclass
from enum import Enum
from math import isfinite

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
        numeric_values = (
            scenario.entry_reference, scenario.invalidation_price,
            scenario.risk_distance,
        )
        if scenario.target_reference is not None:
            numeric_values += (scenario.target_reference,)
        prices_valid = all(
            not isinstance(value, bool) and isinstance(value, (int, float))
            and isfinite(value) and value > 0
            for value in numeric_values
        )
        directional_levels_valid = (
            scenario.invalidation_price < scenario.entry_reference
            and (scenario.target_reference is None or scenario.target_reference > scenario.entry_reference)
            if scenario.direction == Direction.LONG else
            scenario.invalidation_price > scenario.entry_reference
            and (scenario.target_reference is None or scenario.target_reference < scenario.entry_reference)
        ) if scenario.direction in (Direction.LONG, Direction.SHORT) else False
        if (
            isinstance(scenario.created_at_ms, bool)
            or not isinstance(scenario.created_at_ms, int)
            or scenario.created_at_ms <= 0
            or scenario.direction not in (Direction.LONG, Direction.SHORT)
            or not isinstance(scenario.symbol, str) or not scenario.symbol.strip()
            or not isinstance(scenario.timeframe, str) or not scenario.timeframe.strip()
            or not prices_valid or not directional_levels_valid
            or scenario.risk_distance <= 0
            or abs(abs(scenario.entry_reference - scenario.invalidation_price) - scenario.risk_distance) > max(1e-8, scenario.risk_distance * 1e-6)
        ):
            return ScenarioMonitorResult(
                EngineStatus.ERROR, ScenarioState.ACTIVE, 0,
                reason="SCENARIO_METADATA_INVALID",
                warnings=report.warnings,
            )

        if scenario.created_at_ms > prepared.as_of_ms:
            return ScenarioMonitorResult(
                EngineStatus.ERROR, ScenarioState.ACTIVE, 0,
                reason="SCENARIO_CREATED_AFTER_MONITOR_AS_OF",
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
