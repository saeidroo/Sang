"""Real Binance Spot daily outcome replay for Storm Genesis Lesson 24.

The archive close timestamp is inclusive; the test converts it to an exclusive
boundary and uses bar-close as an availability proxy. The fixed BTC/ETH set and
flat 1 bps cost are test assumptions, not a claim about first-seen latency,
account fee tier, borrow cost, or future profitability.
"""
from __future__ import annotations

import csv
import io
import os
import zipfile
from pathlib import Path

from backend.learning.storm_genesis_historical_sources import (
    build_genesis_historical_payload,
    replay_genesis_historical_payload,
)

OBSERVED_AT_MS = 1_711_929_600_000  # 2024-04-01 00:00:00 UTC
DATASETS = {
    "BTCUSDT": "STORM_GENESIS_L24_BTCUSDT_1D_ZIP",
    "ETHUSDT": "STORM_GENESIS_L24_ETHUSDT_1D_ZIP",
}
SOURCE_ID = "binance_vision:spot:daily_klines"
DAY_MS = 86_400_000


def _read_binance_spot_daily(path: Path) -> list[dict]:
    assert path.is_file() and path.stat().st_size > 0, f"missing archive: {path}"
    with zipfile.ZipFile(path) as archive:
        csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        assert len(csv_names) == 1, f"expected one CSV in {path.name}"
        with archive.open(csv_names[0]) as raw:
            rows = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
            bars = []
            for row in rows:
                if len(row) < 7:
                    continue
                try:
                    open_ms = int(row[0])
                    close_inclusive_ms = int(row[6])
                    open_price, high, low, close = map(float, row[1:5])
                    volume = float(row[5])
                except (TypeError, ValueError):
                    continue
                close_ms = close_inclusive_ms + 1
                if close_ms > OBSERVED_AT_MS:
                    continue
                assert close_ms - open_ms == DAY_MS
                assert min(open_price, high, low, close, volume) >= 0
                assert min(open_price, high, low, close) > 0
                assert high >= max(open_price, close, low)
                assert low <= min(open_price, close, high)
                bars.append({
                    "open_time_ms": open_ms,
                    "close_time_ms": close_ms,
                    "available_at_ms": close_ms,
                    "open": open_price,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": volume,
                })
    bars.sort(key=lambda item: item["open_time_ms"])
    assert len(bars) == 31, f"expected 31 daily bars, got {len(bars)}"
    assert len({row["open_time_ms"] for row in bars}) == len(bars)
    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == DAY_MS
        for previous, current in zip(bars, bars[1:])
    ), f"{path.name} contains a daily gap"
    assert bars[-1]["close_time_ms"] == OBSERVED_AT_MS
    return bars


def _load_archives() -> dict[str, list[dict]]:
    output = {}
    for symbol, env_key in DATASETS.items():
        raw_path = os.environ.get(env_key)
        assert raw_path, f"{env_key} must point to a checksum-verified archive"
        output[symbol] = _read_binance_spot_daily(Path(raw_path))
    return output


def _build_outcome_samples(bars_by_symbol: dict[str, list[dict]]) -> list[dict]:
    samples = []
    for symbol, bars in bars_by_symbol.items():
        instrument = f"BINANCE:SPOT:{symbol}"
        for index in range(len(bars) - 1):
            current, following = bars[index], bars[index + 1]
            decision_time = current["close_time_ms"]
            assert following["open_time_ms"] == decision_time
            for side in ("long", "short"):
                samples.append({
                    "sample_id": f"{symbol}:{decision_time}:{side}",
                    "candidate_id": f"historical-candidate:{symbol}:{decision_time}:{side}",
                    "candidate_side": side,
                    "instrument_id": instrument,
                    "source_id": SOURCE_ID,
                    "contract_model": "spot",
                    "cost_scope": "all_in_bps",
                    "shorting_enabled": side == "short",
                    "decision_time_ms": decision_time,
                    "decision_available_at_ms": decision_time,
                    "entry_time_ms": following["open_time_ms"],
                    "exit_time_ms": following["close_time_ms"],
                    "outcome_available_at_ms": following["close_time_ms"],
                    "entry_price": following["open"],
                    "exit_price": following["close"],
                    # Fixed scenario assumption for validator replay, not actual fees.
                    "total_cost_bps": 1.0,
                })
    return samples


def _policy() -> dict:
    return {
        "train_fraction": 0.6,
        "min_train_samples": 40,
        "min_oos_samples": 20,
        "embargo_ms": 0,
        "positive_label_threshold_bps": 1.0,
        "negative_label_threshold_bps": 1.0,
        "min_oos_positive": 1,
        "min_oos_negative": 1,
        "min_oos_instruments": 2,
    }


def _dataset_metadata() -> dict:
    return {
        "dataset_version": "binance-spot-daily-btc-eth-2024-03-v1",
        "universe_snapshot_id": "predeclared-btc-eth-spot-2024-03",
        "label_policy_version": "next-session-open-to-close-flat-cost-1bps-v1",
        "survivorship_controlled": True,
        "available_at_ms": OBSERVED_AT_MS,
    }


def test_real_btc_eth_spot_archives_build_lesson24_and_reach_genesis_consensus():
    bars_by_symbol = _load_archives()
    samples = _build_outcome_samples(bars_by_symbol)
    assert len(samples) == 120
    assert {row["instrument_id"] for row in samples} == {
        "BINANCE:SPOT:BTCUSDT", "BINANCE:SPOT:ETHUSDT",
    }
    assert {row["candidate_side"] for row in samples} == {"long", "short"}
    assert all(row["decision_time_ms"] < row["entry_time_ms"] for row in samples)

    research_payload = {
        "lesson_24_payload": {
            "samples": samples,
            "policy": _policy(),
            "dataset_metadata": _dataset_metadata(),
        }
    }
    primary = bars_by_symbol["BTCUSDT"]
    payload = build_genesis_historical_payload(
        symbol="BTCUSDT",
        instrument_id="BINANCE:SPOT:BTCUSDT",
        interval_ms=DAY_MS,
        observed_at_ms=OBSERVED_AT_MS,
        bars=primary,
        source_id=SOURCE_ID,
        close_time_semantics="exclusive",
        research_payload=research_payload,
    )
    output = replay_genesis_historical_payload(payload)

    lesson = output["lesson_21_to_24"]["lessons"]["24"]
    registry = output["consensus"]["lesson_statuses"]["24"]
    gate = output["consensus"]["walk_forward_validation_gate"]
    assert lesson["status"] == "available"
    assert lesson["validation_gate"] == "pass"
    assert lesson["validation_ready"] is True
    assert lesson["sample_count"] == 120
    assert lesson["chronological_split"]["split_unit"] == "unique_decision_timestamp"
    assert lesson["chronological_split"]["same_decision_timestamp_never_split"] is True
    assert lesson["chronological_split"]["train_count_after_purge"] >= 40
    assert lesson["chronological_split"]["oos_count"] >= 20
    assert lesson["chronological_split"]["oos_instrument_ids"] == [
        "BINANCE:SPOT:BTCUSDT", "BINANCE:SPOT:ETHUSDT",
    ]
    assert lesson["calibration_activated"] is False
    assert lesson["score"] is None
    assert registry["status"] == "available"
    assert registry["time_valid"] is True
    assert registry["source_identity_valid"] is True
    assert gate["lesson_24_passed"] is True
    assert gate["validation_gate"] == "pass"
    assert output["mode"] == "SHADOW_ONLY"
    assert output["real_orders_enabled"] is False
    assert output["affects_radar_membership"] is False
    assert output["affects_radar_order"] is False
    assert output["affects_radar_rank"] is False
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
