"""Checksum-verified BTC/ETH daily history for Lesson 26 training and OOS replay.

Training uses 2022-2023; the untouched chronological OOS window is 2024.
Candle close is only a conservative availability proxy, not provider first-seen.
The fixed 10 bps all-in cost is a test scenario, not a fee-tier assertion.
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import zipfile
from pathlib import Path

from backend.learning.storm_genesis_market_dynamics import (
    evaluate_previous_day_candle_learning,
    run_lessons_26_to_30,
    train_previous_day_candle_rules,
)

DAY_MS = 86_400_000
SOURCE_ID = "binance_vision:spot:daily_klines"
SYMBOLS = ("BTCUSDT", "ETHUSDT")
YEARS = (2022, 2023, 2024)
ALL_IN_COST_BPS = 10.0


def _archive_path(symbol: str, year: int, month: int) -> Path:
    key = f"STORM_GENESIS_{symbol}_{year}_{month:02d}_ZIP"
    raw = os.environ.get(key)
    assert raw, f"{key} must be set by the checksum-verifying Foundation workflow"
    return Path(raw)


def _read_month(symbol: str, year: int, month: int) -> list[dict]:
    path = _archive_path(symbol, year, month)
    checksum_path = Path(str(path) + ".CHECKSUM")
    assert path.is_file() and path.stat().st_size > 0, f"missing Binance archive {path}"
    assert checksum_path.is_file(), f"missing Binance checksum sidecar {checksum_path}"
    checksum_text = checksum_path.read_text(encoding="ascii", errors="strict")
    digest_match = re.search(r"\b([0-9a-fA-F]{64})\b", checksum_text)
    assert digest_match, f"invalid Binance checksum sidecar: {checksum_path}"
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    assert actual == digest_match.group(1).lower(), f"SHA-256 mismatch: {path.name}"

    bars = []
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        assert len(names) == 1, f"expected one CSV in {path.name}"
        with archive.open(names[0]) as raw:
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
            for row in reader:
                if len(row) < 7:
                    continue
                try:
                    opened = int(row[0])
                    closed = int(row[6]) + 1  # Binance close time is inclusive.
                    op, high, low, cl = map(float, row[1:5])
                except (TypeError, ValueError):
                    continue
                if opened >= 100_000_000_000_000:
                    opened //= 1000
                    closed //= 1000
                assert closed-opened == DAY_MS
                assert opened % DAY_MS == 0
                assert min(op, high, low, cl) > 0
                assert high >= max(op, cl, low)
                assert low <= min(op, cl, high)
                bars.append({
                    "evidence_id": f"binance-vision:{symbol}:1d:{opened}",
                    "open_time_ms": opened,
                    "close_time_ms": closed,
                    # CSV does not publish first-seen time; close is a conservative proxy.
                    "available_at_ms": closed,
                    "open": op, "high": high, "low": low, "close": cl,
                })
    bars.sort(key=lambda item: item["open_time_ms"])
    assert bars, f"empty Binance daily archive: {path.name}"
    assert len({bar["open_time_ms"] for bar in bars}) == len(bars)
    return bars


def _load_symbol(symbol: str) -> tuple[list[dict], list[dict]]:
    yearly = {}
    for year in YEARS:
        rows = []
        for month in range(1, 13):
            rows.extend(_read_month(symbol, year, month))
        rows.sort(key=lambda item: item["open_time_ms"])
        expected = 366 if year == 2024 else 365
        assert len(rows) == expected, f"{symbol} {year}: expected {expected} bars, got {len(rows)}"
        assert all(
            right["open_time_ms"]-left["open_time_ms"] == DAY_MS
            for left, right in zip(rows, rows[1:])
        ), f"{symbol} {year}: daily archive gap"
        yearly[year] = rows

    training = yearly[2022] + yearly[2023]
    oos = yearly[2024]
    assert training[-1]["close_time_ms"] == oos[0]["open_time_ms"]
    assert not ({row["evidence_id"] for row in training}
                & {row["evidence_id"] for row in oos})
    return training, oos


def _daily_payload(symbol: str, bars: list[dict]) -> dict:
    return {
        "status": "available",
        "source_id": SOURCE_ID,
        "instrument_id": f"BINANCE:SPOT:{symbol}",
        "available_at_ms": max(row["available_at_ms"] for row in bars),
        "as_of_ms": max(row["close_time_ms"] for row in bars),
        "timezone": "UTC",
        "interval_ms": DAY_MS,
        "max_bar_age_ms": 2*DAY_MS,
        "fully_closed": True,
        "bars": bars,
    }


def test_real_btc_eth_training_and_chronological_2024_oos_replay_reach_lesson30():
    for symbol in SYMBOLS:
        training_bars, oos_bars = _load_symbol(symbol)
        cutoff = training_bars[-1]["close_time_ms"]
        training = train_previous_day_candle_rules(
            training_bars,
            instrument_id=f"BINANCE:SPOT:{symbol}",
            source_id=SOURCE_ID,
            as_of_ms=cutoff,
            available_at_ms=training_bars[-1]["available_at_ms"],
            min_samples=8,
            all_in_cost_bps=ALL_IN_COST_BPS,
            min_edge_bps=2.0,
            doji_max_body_to_range=0.1,
        )
        assert training["status"] == "available", (
            f"{symbol} training did not produce enough verified rule samples: {training}"
        )
        assert training["training_bar_count"] == len(training_bars)
        assert training["min_samples"] == 8
        assert training["training_cutoff_ms"] == cutoff
        assert training["available_at_ms"] <= oos_bars[0]["open_time_ms"]
        assert all(rule["min_samples"] == 8 for rule in training["trained_rules"])

        pattern_matches = 0
        directional_hypotheses = 0
        correct = 0
        evaluated_sessions = 0
        for index in range(1, len(oos_bars)-1):
            previous, current, outcome = (
                oos_bars[index-1], oos_bars[index], oos_bars[index+1]
            )
            daily = _daily_payload(symbol, [previous, current])
            result = evaluate_previous_day_candle_learning(
                training, daily, observed_at_ms=current["close_time_ms"]
            )
            assert result["status"] == "available", (symbol, current, result.get("reason"), result)
            assert result["instrument_id"] == f"BINANCE:SPOT:{symbol}"
            assert result["training_and_market_evidence_separate"] is True
            assert result["directional_vote_created"] is False
            assert result["score"] is None
            pattern_matches += result["pattern_match_count"]
            evaluated_sessions += 1

            net_return_bps = (
                (outcome["close"]/outcome["open"]-1.0)*10_000.0
                - ALL_IN_COST_BPS
            )
            for match in result["pattern_matches"]:
                direction = match["learned_expected_direction"]
                if direction not in {"bullish", "bearish"}:
                    assert match["abstain_reason"] is not None
                    continue
                directional_hypotheses += 1
                if ((direction == "bullish" and net_return_bps > 0)
                        or (direction == "bearish" and net_return_bps < 0)):
                    correct += 1

        assert evaluated_sessions == 364
        assert pattern_matches >= 10, f"{symbol}: unexpectedly low OOS pattern coverage"
        assert directional_hypotheses <= pattern_matches
        hit_rate = correct/directional_hypotheses if directional_hypotheses else None
        print({
            "symbol": symbol,
            "training_bars": len(training_bars),
            "oos_bars": len(oos_bars),
            "training_rules": training["trained_rules"],
            "oos_sessions_evaluated": evaluated_sessions,
            "oos_pattern_matches": pattern_matches,
            "directional_hypotheses": directional_hypotheses,
            "directionally_correct": correct,
            "oos_hit_rate_descriptive_only": hit_rate,
            "all_in_cost_bps_assumption": ALL_IN_COST_BPS,
        })

        # Verify the same fitted rules traverse the 26-30 shadow runner/audit.
        latest_daily = _daily_payload(symbol, oos_bars[-2:])
        runner = run_lessons_26_to_30({
            "previous_day_training": training,
            "daily_candles": latest_daily,
            "lesson_results_1_to_25": {},
        }, observed_at_ms=latest_daily["as_of_ms"])
        assert runner["mode"] == "SHADOW_ONLY"
        assert runner["lessons"]["26"]["status"] == "available"
        assert runner["lessons"]["30"]["previous_day_candle_learning"]["status"] == "available"
        assert runner["genesis_score"] is None
        assert runner["verdict"] == "UNKNOWN"
        assert runner["real_orders_enabled"] is False
