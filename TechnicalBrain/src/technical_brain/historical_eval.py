"""Leakage-aware fixed-horizon historical evaluation of the standalone brain."""

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from math import isfinite

from .contracts import AnalysisRequest, Direction, EngineStatus
from .runner import run_analysis
from .validation import prepare_request


def _timeframe_interval_ms(timeframe: str) -> int | None:
    match = re.fullmatch(r"([1-9][0-9]*)(s|m|h|d|w)", timeframe)
    if not match:
        return None
    amount = int(match.group(1))
    unit_ms = {"s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}
    return amount * unit_ms[match.group(2)]


@dataclass(frozen=True)
class EvaluationConfig:
    min_history: int = 100
    horizon_bars: int = 1
    fee_bps_per_side: float = 0.0
    slippage_bps_per_side: float = 0.0
    min_coverage: float = 0.40

    def __post_init__(self):
        for name in ("min_history", "horizon_bars"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name}_must_be_positive_integer")
        for name in ("fee_bps_per_side", "slippage_bps_per_side", "min_coverage"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
                raise ValueError(f"{name}_must_be_finite")
        if self.fee_bps_per_side < 0 or self.slippage_bps_per_side < 0:
            raise ValueError("costs_must_be_non_negative")
        if not 0 <= self.min_coverage <= 1:
            raise ValueError("min_coverage_must_be_between_0_and_1")


@dataclass(frozen=True)
class HistoricalTrade:
    signal_time_ms: int
    entry_time_ms: int
    exit_time_ms: int
    direction: Direction
    entry_price: float
    exit_price: float
    gross_return: float
    cost_return: float
    net_return: float
    score: float
    coverage: float


@dataclass(frozen=True)
class HistoricalEvaluation:
    symbol: str
    timeframe: str
    dataset_sha256: str
    candles_used: int
    candidate_bars: int
    trades: tuple[HistoricalTrade, ...]
    abstained: int
    neutral: int
    unavailable: int
    skipped_overlap: int
    long_trades: int
    short_trades: int
    wins: int
    losses: int
    win_rate: float | None
    average_net_return: float | None
    expectancy: float | None
    profit_factor: float | None
    max_drawdown: float | None
    status: EngineStatus
    warnings: tuple[str, ...] = ()


def evaluate_history(
    request: AnalysisRequest,
    config: EvaluationConfig = EvaluationConfig(),
    engines=None,
) -> HistoricalEvaluation:
    """Evaluate only prefix-known signals; enter next open, exit at horizon close.

    A single position is allowed at a time. While it is open, new candidate
    signals are skipped. This avoids overlapping fixed-horizon observations
    being misrepresented as independent portfolio trades.
    """
    prepared, report = prepare_request(request)
    if prepared is None or not report.valid:
        raise ValueError("INVALID_HISTORICAL_DATA:" + ",".join(report.errors))
    candles = prepared.candles
    digest_payload = [
        [c.open_time_ms, c.close_time_ms, c.open, c.high, c.low, c.close, c.volume]
        for c in candles
    ]
    dataset_hash = sha256(json.dumps(
        digest_payload, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")).hexdigest()

    candidate_bars = max(0, len(candles) - config.min_history - config.horizon_bars + 1)
    trades = []
    abstained = neutral = unavailable = skipped_overlap = 0
    i = config.min_history - 1
    last_exit_index = -1
    cost_return = 2.0 * (
        config.fee_bps_per_side + config.slippage_bps_per_side
    ) / 10000.0
    gap_warnings: list[str] = []

    while i < len(candles) - config.horizon_bars:
        if i < last_exit_index:
            skipped_overlap += 1
            i += 1
            continue

        prefix = candles[:i + 1]
        point_in_time = AnalysisRequest(
            symbol=prepared.symbol,
            timeframe=prepared.timeframe,
            as_of_ms=prefix[-1].close_time_ms,
            candles=prefix,
        )
        result = (
            run_analysis(point_in_time)
            if engines is None
            else run_analysis(point_in_time, engines=engines)
        )
        if result.direction == Direction.UNAVAILABLE:
            unavailable += 1
            abstained += 1
            i += 1
            continue
        if result.direction == Direction.NEUTRAL:
            neutral += 1
            abstained += 1
            i += 1
            continue
        if result.direction not in (Direction.LONG, Direction.SHORT):
            unavailable += 1
            abstained += 1
            i += 1
            continue
        if result.score is None or result.coverage < config.min_coverage:
            unavailable += 1
            abstained += 1
            i += 1
            continue

        entry_index = i + 1
        exit_index = i + config.horizon_bars

        # Do not silently compress missing/irregular market time into adjacent bars.
        interval_ms = _timeframe_interval_ms(prepared.timeframe)
        if interval_ms is not None and any(
            candles[index].open_time_ms - candles[index - 1].open_time_ms != interval_ms
            for index in range(i + 1, exit_index + 1)
        ):
            unavailable += 1
            abstained += 1
            metric_gap_warning = "HISTORICAL_GAP_CROSSED_TRADE_SKIPPED"
            if metric_gap_warning not in gap_warnings:
                gap_warnings.append(metric_gap_warning)
            i += 1
            continue

        entry = candles[entry_index].open
        exit_price = candles[exit_index].close
        if not all(
            not isinstance(value, bool) and isinstance(value, (int, float))
            and isfinite(value) and value > 0
            for value in (entry, exit_price)
        ):
            unavailable += 1
            abstained += 1
            i += 1
            continue

        raw_return = (exit_price - entry) / entry
        gross = raw_return if result.direction == Direction.LONG else -raw_return
        net = gross - cost_return
        trades.append(HistoricalTrade(
            signal_time_ms=candles[i].close_time_ms,
            entry_time_ms=candles[entry_index].open_time_ms,
            exit_time_ms=candles[exit_index].close_time_ms,
            direction=result.direction,
            entry_price=entry,
            exit_price=exit_price,
            gross_return=gross,
            cost_return=cost_return,
            net_return=net,
            score=result.score,
            coverage=result.coverage,
        ))
        last_exit_index = exit_index
        i += 1

    returns = [trade.net_return for trade in trades]
    wins = sum(value > 0 for value in returns)
    losses = sum(value < 0 for value in returns)
    positive = sum(value for value in returns if value > 0)
    negative = -sum(value for value in returns if value < 0)
    average = sum(returns) / len(returns) if returns else None
    profit_factor = positive / negative if negative > 0 else None
    metric_warnings = list(report.warnings)
    metric_warnings.extend(gap_warnings)
    if positive > 0 and negative == 0:
        metric_warnings.append("PROFIT_FACTOR_UNDEFINED_NO_LOSSES")

    # Sequential non-overlapping trade returns; no leverage or compounding
    # beyond a unit-equity multiplicative series is assumed.
    equity = peak = 1.0
    max_drawdown = 0.0
    for value in returns:
        equity *= max(0.0, 1.0 + value)
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)

    return HistoricalEvaluation(
        symbol=prepared.symbol,
        timeframe=prepared.timeframe,
        dataset_sha256=dataset_hash,
        candles_used=len(candles),
        candidate_bars=candidate_bars,
        trades=tuple(trades),
        abstained=abstained,
        neutral=neutral,
        unavailable=unavailable,
        skipped_overlap=skipped_overlap,
        long_trades=sum(t.direction == Direction.LONG for t in trades),
        short_trades=sum(t.direction == Direction.SHORT for t in trades),
        wins=wins,
        losses=losses,
        win_rate=wins / len(trades) if trades else None,
        average_net_return=average,
        expectancy=average,
        profit_factor=profit_factor,
        max_drawdown=max_drawdown if trades else None,
        status=EngineStatus.VALID if trades else EngineStatus.ABSTAIN,
        warnings=tuple(dict.fromkeys(metric_warnings)),
    )
