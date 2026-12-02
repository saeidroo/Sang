"""Offline Tardis book_snapshot_25 adapter for Storm Genesis Lesson 38."""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Iterable

from backend.learning.storm_genesis_lessons_36_40 import analyze_liquidity_resilience

DEPTH_METRIC_ID = "top25_min_side_quote_notional_within_50bps_v1"


@dataclass(frozen=True)
class BookSnapshot:
    exchange: str
    symbol: str
    exchange_time_ms: int
    available_time_ms: int
    row_index: int
    mid_price: float
    depth_quote_notional: float
    evidence_id: str


def _positive(value, code):
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(code) from exc
    if not math.isfinite(n) or n <= 0:
        raise ValueError(code)
    return n


def _time_us(value):
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid_tardis_timestamp_us") from exc
    if n <= 0:
        raise ValueError("invalid_tardis_timestamp_us")
    return n


def _time_ms(value):
    return _time_us(value) // 1000


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _level(row, side, index):
    p, a = row.get(f"{side}[{index}].price", ""), row.get(f"{side}[{index}].amount", "")
    if p in ("", None) and a in ("", None):
        return None
    if p in ("", None) or a in ("", None):
        raise ValueError("partial_book_level")
    return _positive(p, "invalid_level_price"), _positive(a, "invalid_level_amount")


def parse_book_snapshot_rows(rows: Iterable[dict], *, expected_exchange=None, expected_symbol=None,
                             band_bps=50.0, max_local_exchange_lag_ms=60_000):
    """Parse in original file order; invalid records fail closed."""
    if not math.isfinite(band_bps) or band_bps <= 0 or max_local_exchange_lag_ms < 0:
        raise ValueError("invalid_parser_policy")
    result = []
    archive_exchange = archive_symbol = None
    for row_index, row in enumerate(rows):
        exchange, symbol = (row.get("exchange") or "").strip(), (row.get("symbol") or "").strip()
        if not exchange or not symbol:
            raise ValueError("missing_exchange_or_symbol")
        if archive_exchange is None:
            archive_exchange, archive_symbol = exchange, symbol
        elif exchange != archive_exchange or symbol != archive_symbol:
            raise ValueError("mixed_exchange_or_symbol_in_archive")
        if expected_exchange and exchange != expected_exchange:
            raise ValueError("unexpected_exchange")
        if expected_symbol and symbol != expected_symbol:
            raise ValueError("unexpected_symbol")
        ts_us = _time_us(row.get("timestamp"))
        available_us = _time_us(row.get("local_timestamp"))
        if available_us < ts_us or available_us - ts_us > max_local_exchange_lag_ms * 1000:
            raise ValueError("invalid_local_exchange_timestamp_order_or_lag")
        ts, available = ts_us // 1000, available_us // 1000
        asks, bids = [], []
        for i in range(25):
            ask, bid = _level(row, "asks", i), _level(row, "bids", i)
            if ask:
                asks.append(ask)
            if bid:
                bids.append(bid)
        if not asks or not bids:
            raise ValueError("empty_book_side")
        # Tardis emits ordered book levels. Do not silently sort malformed
        # snapshots: that could hide a broken or misaligned depth record.
        ask_prices = [p for p, _ in asks]
        bid_prices = [p for p, _ in bids]
        if len(set(ask_prices)) != len(ask_prices) or len(set(bid_prices)) != len(bid_prices):
            raise ValueError("duplicate_book_level_price")
        if any(right <= left for left, right in zip(ask_prices, ask_prices[1:])):
            raise ValueError("ask_levels_not_strictly_ascending")
        if any(right >= left for left, right in zip(bid_prices, bid_prices[1:])):
            raise ValueError("bid_levels_not_strictly_descending")
        best_ask, best_bid = asks[0][0], bids[0][0]
        if best_ask <= best_bid:
            raise ValueError("crossed_or_locked_book")
        mid = (best_ask + best_bid) / 2.0
        band = band_bps / 10_000.0
        ask_depth = sum(p * a for p, a in asks if p <= mid * (1 + band))
        bid_depth = sum(p * a for p, a in bids if p >= mid * (1 - band))
        depth = min(ask_depth, bid_depth)
        if not math.isfinite(depth) or depth <= 0:
            raise ValueError("zero_or_invalid_depth")
        identity = f"{exchange}|{symbol}|{ts}|{available}|{row_index}"
        evidence = "tardis-book25:" + hashlib.sha256(identity.encode()).hexdigest()
        result.append(BookSnapshot(exchange, symbol, ts, available, row_index, mid, depth, evidence))
    if not result:
        raise ValueError("empty_tardis_archive")
    return result


def read_tardis_book_snapshot_csv(path, **kwargs):
    """Read an existing local CSV/CSV.GZ; never downloads or connects to a service."""
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig", newline="") as stream:
        return parse_book_snapshot_rows(csv.DictReader(stream), **kwargs)


def extract_lesson38_observations(snapshots, *, instrument_id, observed_at_ms, baseline_window=20,
                                  min_baseline_snapshots=10, shock_drop_pct=35.0,
                                  target_post_shock_delay_ms=5000, post_shock_delay_tolerance_ms=1000,
                                  refractory_ms=30000, max_pre_shock_gap_ms=2000,
                                  source_id="tardis_book_snapshot_25"):
    """Detect drops against trailing-only median and sample one fixed post-shock horizon."""
    if not instrument_id or not source_id or observed_at_ms <= 0:
        raise ValueError("invalid_replay_identity_or_cutoff")
    if min_baseline_snapshots < 2 or baseline_window < min_baseline_snapshots:
        raise ValueError("invalid_baseline_window")
    if not 0 < shock_drop_pct < 100 or target_post_shock_delay_ms <= 0:
        raise ValueError("invalid_shock_or_horizon_policy")
    if min(post_shock_delay_tolerance_ms, refractory_ms, max_pre_shock_gap_ms) < 0:
        raise ValueError("invalid_replay_tolerance")
    # Tardis files preserve capture order (local_timestamp), not necessarily
    # monotonic exchange timestamps. Keep that order as the causal sequence;
    # reject only duplicate/regressing row positions, never silently sort rows.
    for prev, cur in zip(snapshots, snapshots[1:]):
        if cur.row_index <= prev.row_index:
            raise ValueError("snapshot_capture_order_not_monotonic")
    eligible = [s for s in snapshots if s.available_time_ms <= observed_at_ms]
    output, last_event = [], -10**30
    for i, shock in enumerate(eligible):
        if shock.exchange_time_ms - last_event < refractory_ms:
            continue
        # Use only earlier captured snapshots whose exchange time precedes the
        # shock and which were already available when the shock arrived. Exchange
        # timestamps may regress in capture order, so filter by event time rather
        # than assuming the immediately preceding rows are chronologically prior.
        prior = [s for s in eligible[:i]
                 if s.exchange_time_ms < shock.exchange_time_ms
                 and s.available_time_ms <= shock.available_time_ms]
        prior = prior[-baseline_window:]
        if len(prior) < min_baseline_snapshots:
            continue
        baseline = median(s.depth_quote_notional for s in prior)
        pre = max(prior, key=lambda s: (s.exchange_time_ms, s.row_index))
        if shock.exchange_time_ms - pre.exchange_time_ms > max_pre_shock_gap_ms:
            continue
        if shock.depth_quote_notional > baseline * (1 - shock_drop_pct / 100):
            continue
        target = shock.exchange_time_ms + target_post_shock_delay_ms
        candidates = [s for s in eligible[i + 1:]
                      if shock.exchange_time_ms < s.exchange_time_ms
                      and abs(s.exchange_time_ms - target) <= post_shock_delay_tolerance_ms]
        if not candidates:
            continue
        post = min(candidates, key=lambda s: (abs(s.exchange_time_ms - target), s.row_index))
        baseline_evidence_ids = [s.evidence_id for s in prior]
        evidence_material = "|".join((*baseline_evidence_ids, shock.evidence_id, post.evidence_id))
        composite_evidence_id = "tardis-book25-event:" + hashlib.sha256(
            evidence_material.encode("utf-8")).hexdigest()
        output.append({
            "source_id": source_id, "instrument_id": instrument_id,
            "event_id": f"{source_id}:{instrument_id}:{shock.exchange_time_ms}:{shock.row_index}",
            "depth_metric_id": DEPTH_METRIC_ID,
            "pre_shock_snapshot_time_ms": pre.exchange_time_ms,
            "shock_time_ms": shock.exchange_time_ms,
            "post_shock_snapshot_time_ms": post.exchange_time_ms,
            "pre_shock_depth": baseline, "post_shock_depth": post.depth_quote_notional,
            "baseline_snapshot_count": len(prior),
            "baseline_evidence_ids": baseline_evidence_ids,
            "baseline_window_start_ms": min(s.exchange_time_ms for s in prior),
            "baseline_window_end_ms": max(s.exchange_time_ms for s in prior),
            "available_at_ms": max(pre.available_time_ms, shock.available_time_ms, post.available_time_ms),
            "evidence_id": composite_evidence_id,
        })
        last_event = shock.exchange_time_ms
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline Tardis book_snapshot_25 Lesson 38 replay")
    parser.add_argument("archive")
    parser.add_argument("--exchange")
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--instrument-id", required=True)
    parser.add_argument("--observed-at-ms", required=True, type=int)
    parser.add_argument("--output", default="-")
    parser.add_argument("--baseline-window", type=int, default=20)
    parser.add_argument("--min-baseline-snapshots", type=int, default=10)
    parser.add_argument("--shock-drop-pct", type=float, default=35.0)
    parser.add_argument("--target-post-shock-delay-ms", type=int, default=5000)
    parser.add_argument("--post-shock-delay-tolerance-ms", type=int, default=1000)
    parser.add_argument("--refractory-ms", type=int, default=30000)
    parser.add_argument("--max-pre-shock-gap-ms", type=int, default=2000)
    parser.add_argument("--max-age-ms", type=int, default=86_400_000)
    parser.add_argument("--min-shocks", type=int, default=3)
    parser.add_argument("--min-recovery-ratio", type=float, default=0.8)
    args = parser.parse_args(argv)
    path = Path(args.archive)
    snapshots = read_tardis_book_snapshot_csv(path, expected_exchange=args.exchange, expected_symbol=args.symbol)
    observations = extract_lesson38_observations(
        snapshots, instrument_id=args.instrument_id, observed_at_ms=args.observed_at_ms,
        baseline_window=args.baseline_window, min_baseline_snapshots=args.min_baseline_snapshots,
        shock_drop_pct=args.shock_drop_pct, target_post_shock_delay_ms=args.target_post_shock_delay_ms,
        post_shock_delay_tolerance_ms=args.post_shock_delay_tolerance_ms,
        refractory_ms=args.refractory_ms, max_pre_shock_gap_ms=args.max_pre_shock_gap_ms)
    policy_available_at_ms = max(
        (row["available_at_ms"] for row in observations),
        default=args.observed_at_ms,
    )
    lesson38_result = analyze_liquidity_resilience(
        observations, observed_at_ms=args.observed_at_ms,
        policy={
            "instrument_id": args.instrument_id,
            "depth_metric_id": DEPTH_METRIC_ID,
            "available_at_ms": policy_available_at_ms,
            "max_age_ms": args.max_age_ms,
            "min_shocks": args.min_shocks,
            "min_recovery_ratio": args.min_recovery_ratio,
            "target_post_shock_delay_ms": args.target_post_shock_delay_ms,
            "post_shock_delay_tolerance_ms": args.post_shock_delay_tolerance_ms,
            "max_pre_shock_gap_ms": args.max_pre_shock_gap_ms,
        },
    )
    digest = _sha256_file(path)
    report = {
        "adapter_version": "tardis-book-snapshot-25-replay-v2", "mode": "offline_historical_only",
        "archive_name": path.name, "archive_sha256": digest, "exchange": args.exchange,
        "symbol": args.symbol, "instrument_id": args.instrument_id, "depth_metric_id": DEPTH_METRIC_ID,
        "depth_metric_definition": "minimum bid/ask quote-notional within 50 bps of mid, at most 25 levels per side",
        "snapshot_count": len(snapshots), "observation_count": len(observations),
        "observed_at_ms": args.observed_at_ms, "lesson38_result": lesson38_result,
        "genesis_score": None, "verdict": "UNKNOWN", "mode_guard": "SHADOW_ONLY",
        "observations": observations}
    rendered = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output == "-":
        print(rendered)
    else:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
