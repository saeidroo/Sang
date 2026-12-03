"""Offline Tardis options_chain adapter for Storm Genesis Lesson 37.

The adapter consumes local CSV/CSV.GZ archives only. Capture time (local_timestamp)
is the point-in-time availability clock; exchange timestamp is retained in the
evidence identity but is not used to pretend that independently updated contracts
were observed simultaneously.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Iterable

from backend.learning.storm_genesis_lessons_36_40 import (
    analyze_options_volatility_surface, run_lessons_36_to_40,
)

VERSION = "tardis-options-chain-replay-v2"


def _int_us(value, code: str) -> int:
    try:
        # Avoid accepting floats or silently truncating fractional timestamps.
        text = str(value).strip()
        if not text or not re.fullmatch(r"[0-9]+", text):
            raise ValueError
        number = int(text)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(code) from exc
    if number <= 0:
        raise ValueError(code)
    return number


def _finite(value) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _matches_underlying(symbol: str, underlying_index: str, base: str) -> bool:
    base = base.upper()
    symbol = symbol.upper()
    underlying_index = underlying_index.upper()
    if symbol.startswith((base + "-", base + "_", base + "/")):
        return True
    tokens = re.findall(r"[A-Z0-9]+", underlying_index)
    return base in tokens


def parse_tardis_options_chain_rows(
    rows: Iterable[dict],
    *,
    expected_exchange: str,
    instrument_id: str,
    observed_at_ms: int,
    max_snapshot_age_ms: int = 86_400_000,
) -> dict:
    """Select the latest eligible observation for each option contract.

    Tardis documents rows in original capture order. We require nondecreasing
    local_timestamp and use it as both snapshot_time_ms and available_at_ms so
    the Lesson 37 pair-skew check measures capture-time alignment. Exchange
    timestamp is retained in deterministic evidence IDs.
    """
    exchange_expected = str(expected_exchange or "").strip().lower()
    base = str(instrument_id or "").strip().upper()
    if (not exchange_expected or not base or isinstance(observed_at_ms, bool)
            or not isinstance(observed_at_ms, int) or observed_at_ms <= 0
            or isinstance(max_snapshot_age_ms, bool) or not isinstance(max_snapshot_age_ms, int)
            or max_snapshot_age_ms <= 0
            ):
        raise ValueError("invalid_options_replay_policy")

    latest_by_contract = {}
    stats = {
        "records_total": 0, "records_for_underlying": 0,
        "records_after_cutoff": 0, "records_stale": 0,
        "records_expired": 0, "records_missing_delta_or_mark_iv": 0,
        "records_invalid_contract_values": 0,
    }
    archive_exchange = None
    previous_local_us = 0

    for row_index, row in enumerate(rows):
        stats["records_total"] += 1
        if not isinstance(row, dict):
            raise ValueError("options_chain_row_must_be_object")
        exchange = str(row.get("exchange") or "").strip().lower()
        symbol = str(row.get("symbol") or "").strip().upper()
        if not exchange or not symbol:
            raise ValueError("missing_exchange_or_symbol")
        if archive_exchange is None:
            archive_exchange = exchange
        elif exchange != archive_exchange:
            raise ValueError("mixed_exchange_in_options_archive")
        if exchange != exchange_expected:
            raise ValueError("unexpected_options_exchange")

        exchange_us = _int_us(row.get("timestamp"), "invalid_exchange_timestamp_us")
        local_us = _int_us(row.get("local_timestamp"), "invalid_local_timestamp_us")
        if local_us < previous_local_us:
            raise ValueError("options_capture_order_not_monotonic")
        previous_local_us = local_us
        if not _matches_underlying(symbol, str(row.get("underlying_index") or ""), base):
            continue
        stats["records_for_underlying"] += 1
        local_ms = local_us // 1000
        if local_ms > observed_at_ms:
            stats["records_after_cutoff"] += 1
            continue
        if observed_at_ms - local_ms > max_snapshot_age_ms:
            stats["records_stale"] += 1
            continue

        option_type = str(row.get("type") or "").strip().lower()
        delta = _finite(row.get("delta"))
        mark_iv = _finite(row.get("mark_iv"))
        expiry_us = _int_us(row.get("expiration"), "invalid_option_expiration_us")
        strike = _finite(row.get("strike_price"))
        expiry_ms = expiry_us // 1000
        if expiry_ms <= observed_at_ms:
            stats["records_expired"] += 1
            continue
        if delta is None or mark_iv is None:
            stats["records_missing_delta_or_mark_iv"] += 1
            continue
        if (option_type not in {"call", "put"} or strike is None or strike <= 0
                or mark_iv <= 0 or abs(delta) <= 0 or abs(delta) >= 1
                or (option_type == "call" and delta < 0)
                or (option_type == "put" and delta > 0)):
            stats["records_invalid_contract_values"] += 1
            continue

        # Tardis preserves venue-native mark_iv units: Deribit CSV values are
        # percentage points (e.g. 59.63), while OKX Options values are fractions
        # (e.g. 0.6055 == 60.55%). Normalize explicitly by venue; never infer
        # units from a value threshold because that can silently corrupt IV.
        if exchange == "deribit":
            implied_vol_pct = mark_iv
            implied_vol_input_unit = "percent"
        elif exchange == "okex-options":
            implied_vol_pct = mark_iv * 100.0
            implied_vol_input_unit = "fraction"
        else:
            raise ValueError("unsupported_options_iv_unit:" + exchange)
        if not math.isfinite(implied_vol_pct) or implied_vol_pct <= 0 or implied_vol_pct > 1000:
            stats["records_invalid_contract_values"] += 1
            continue

        identity = f"{exchange}|{symbol}|{exchange_us}|{local_us}|{row_index}"
        evidence_id = "tardis-options-chain:" + hashlib.sha256(
            identity.encode("utf-8")
        ).hexdigest()
        latest_by_contract[symbol] = {
            "source_id": exchange,
            "instrument_id": base,
            "contract_id": symbol,
            "option_type": option_type,
            "snapshot_time_ms": local_ms,
            "available_at_ms": local_ms,
            "expiry_time_ms": expiry_ms,
            "delta": delta,
            "implied_vol_pct": implied_vol_pct,
            "implied_vol_unit": "percent",
            "implied_vol_input_unit": implied_vol_input_unit,
            "raw_mark_iv": mark_iv,
            "evidence_id": evidence_id,
            "exchange_timestamp_ms": exchange_us // 1000,
            "capture_row_index": row_index,
            "strike_price": strike,
        }

    observations = sorted(
        latest_by_contract.values(),
        key=lambda item: (item["expiry_time_ms"], item["source_id"], item["contract_id"]),
    )
    stats["selected_contracts"] = len(observations)
    stats["selected_expiries"] = len({item["expiry_time_ms"] for item in observations})
    stats["selected_option_types"] = {
        kind: sum(item["option_type"] == kind for item in observations)
        for kind in ("call", "put")
    }
    stats["oldest_selected_snapshot_ms"] = min(
        (item["snapshot_time_ms"] for item in observations), default=None
    )
    stats["newest_selected_snapshot_ms"] = max(
        (item["snapshot_time_ms"] for item in observations), default=None
    )
    return {
        "adapter_version": VERSION,
        "status": "available" if observations else "partial",
        "exchange": exchange_expected,
        "instrument_id": base,
        "observed_at_ms": observed_at_ms,
        "snapshot_clock": "tardis_local_timestamp_capture_time",
        "availability_clock": "tardis_local_timestamp_capture_time",
        "implied_volatility_unit": "percent",
        "implied_volatility_input_units_by_exchange": {
            "deribit": "percent", "okex-options": "fraction",
        },
        "observations": observations,
        "stats": stats,
        "historical_only": True,
    }


def read_tardis_options_chain_snapshot(path, **kwargs) -> dict:
    """Read an existing local CSV or CSV.GZ file; never performs network I/O."""
    archive = Path(path)
    opener = gzip.open if archive.suffix.lower() == ".gz" else open
    with opener(archive, "rt", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {
            "exchange", "symbol", "timestamp", "local_timestamp", "type",
            "strike_price", "expiration", "mark_iv", "underlying_index", "delta",
        }
        missing = required - set(reader.fieldnames or ())
        if missing:
            raise ValueError("options_chain_missing_columns:" + ",".join(sorted(missing)))
        return parse_tardis_options_chain_rows(reader, **kwargs)


def evaluate_lesson37_archives(archive_specs, *, instrument_id: str, observed_at_ms: int,
                               max_snapshot_age_ms: int = 86_400_000,
                               max_snapshot_skew_ms: int = 3_600_000,
                               min_sources: int = 2, min_tenors: int = 2) -> dict:
    """Parse multiple venue archives and call the existing Lesson 37 engine."""
    all_observations, archive_reports = [], []
    for path, exchange in archive_specs:
        parsed = read_tardis_options_chain_snapshot(
            path, expected_exchange=exchange, instrument_id=instrument_id,
            observed_at_ms=observed_at_ms, max_snapshot_age_ms=max_snapshot_age_ms,
        )
        all_observations.extend(parsed["observations"])
        archive_reports.append({
            "archive": Path(path).name, "exchange": exchange,
            "stats": parsed["stats"], "observations": len(parsed["observations"]),
        })
    available_at_ms = max((x["available_at_ms"] for x in all_observations), default=observed_at_ms)
    policy = {
        "instrument_id": instrument_id,
        "available_at_ms": available_at_ms,
        "max_age_ms": max_snapshot_age_ms,
        "min_sources": min_sources,
        "min_tenors": min_tenors,
        "max_abs_skew_pct": 75.0,
        "max_front_back_inversion_pct": 75.0,
        "max_25d_delta_distance": 0.05,
        "max_snapshot_skew_ms": max_snapshot_skew_ms,
        "max_implied_vol_pct": 1000.0,
    }
    result = analyze_options_volatility_surface(
        all_observations, observed_at_ms=observed_at_ms, policy=policy
    )
    runner = run_lessons_36_to_40(
        {"options_observations": all_observations, "options_policy": policy},
        observed_at_ms=observed_at_ms,
    )
    runner_result = runner["lessons"]["37"]
    if runner_result != result:
        raise RuntimeError("lesson37_runner_result_mismatch")
    return {
        "adapter_version": VERSION,
        "mode": "offline_historical_only",
        "instrument_id": instrument_id,
        "observed_at_ms": observed_at_ms,
        "archive_reports": archive_reports,
        "observation_count": len(all_observations),
        "lesson37_result": result,
        "runner_result": runner_result,
        "runner_status": runner["status"],
        "runner_vote_ready": runner["vote_ready"],
        "affects_radar_membership": runner["affects_radar_membership"],
        "affects_radar_order": runner["affects_radar_order"],
        "affects_radar_rank": runner["affects_radar_rank"],
        "genesis_score": runner["genesis_score"],
        "verdict": runner["verdict"],
        "mode_guard": runner["mode"],
        "read_only": runner["read_only"],
        "real_orders_enabled": runner["real_orders_enabled"],
    }


def _sha256_file(path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline Tardis options_chain Lesson 37 replay")
    parser.add_argument("--deribit", required=True)
    parser.add_argument("--okx", required=True)
    parser.add_argument("--instrument-id", default="BTC")
    parser.add_argument("--observed-at-ms", required=True, type=int)
    parser.add_argument("--max-snapshot-age-ms", type=int, default=1_800_000)
    parser.add_argument("--max-snapshot-skew-ms", type=int, default=300_000)
    parser.add_argument("--output", default="-")
    args = parser.parse_args(argv)
    specs = ((args.deribit, "deribit"), (args.okx, "okex-options"))
    report = evaluate_lesson37_archives(
        specs, instrument_id=args.instrument_id, observed_at_ms=args.observed_at_ms,
        max_snapshot_age_ms=args.max_snapshot_age_ms,
        max_snapshot_skew_ms=args.max_snapshot_skew_ms,
    )
    for item, (path, exchange) in zip(report["archive_reports"], specs):
        item["sha256"] = _sha256_file(path)
        item["compressed_bytes"] = Path(path).stat().st_size
    rendered = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output == "-":
        print(rendered)
    else:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
