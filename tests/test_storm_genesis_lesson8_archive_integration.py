from __future__ import annotations

import bisect
import os
from collections import defaultdict
from pathlib import Path

import pyarrow.parquet as pq

from backend.learning.storm_genesis_context import analyze_crypto_lob_stream_archive


DATA_DIR = Path(os.environ["STORM_GENESIS_L2_ARCHIVE_DIR"])
MARKET_CONTEXT = {
    "venue": "BINANCE",
    "instrument_id": "SOLUSDT",
    "quote_currency": "USDT",
    "quantity_unit": "SOL",
    "price_basis": "quote_per_quantity_unit",
    "contract_multiplier": 1,
}


def _read_snapshot_candidates(path: Path) -> list[dict]:
    table = pq.read_table(path, columns=[
        "timestamp_ms", "exchange", "asset", "side", "price", "quantity",
        "last_update_id",
    ])
    grouped: dict[tuple[int, int], dict] = {}
    for row in table.to_pylist():
        if row.get("exchange") != "binance" or row.get("asset") != "SOLUSDT":
            continue
        timestamp = row.get("timestamp_ms")
        anchor = row.get("last_update_id")
        if not isinstance(timestamp, int) or isinstance(timestamp, bool):
            continue
        if not isinstance(anchor, int) or isinstance(anchor, bool) or anchor < 0:
            continue
        side = row.get("side")
        if side not in ("bid", "ask"):
            continue
        key = (timestamp, anchor)
        group = grouped.setdefault(key, {"timestamp_ms": timestamp,
                                          "last_update_id": anchor,
                                          "bids": [], "asks": []})
        group["bids" if side == "bid" else "asks"].append(row)
    candidates = [
        group for group in grouped.values()
        if group["bids"] and group["asks"]
    ]
    candidates.sort(key=lambda row: (row["timestamp_ms"], row["last_update_id"]))
    if len(candidates) > 12:
        # Sample candidate anchors across the month without loading every diff
        # row around every snapshot.
        indices = sorted({
            round(i * (len(candidates) - 1) / 11) for i in range(12)
        })
        candidates = [candidates[i] for i in indices]
    return candidates


def _collect_depth_windows(path: Path, candidates: list[dict]) -> list[list[dict]]:
    starts = [candidate["timestamp_ms"] - 120_000 for candidate in candidates]
    ends = [candidate["timestamp_ms"] + 120_000 for candidate in candidates]
    windows: list[list[dict]] = [[] for _ in candidates]
    parquet = pq.ParquetFile(path)
    columns = [
        "timestamp_ms", "exchange_ts", "exchange", "asset", "side",
        "price", "quantity", "first_update_id", "last_update_id",
    ]
    for batch in parquet.iter_batches(batch_size=100_000, columns=columns):
        for row in batch.to_pylist():
            if row.get("exchange") != "binance" or row.get("asset") != "SOLUSDT":
                continue
            timestamp = row.get("timestamp_ms")
            if not isinstance(timestamp, int) or isinstance(timestamp, bool):
                continue
            idx = bisect.bisect_right(starts, timestamp) - 1
            if idx >= 0 and timestamp <= ends[idx]:
                windows[idx].append(row)
    return windows


def _find_contiguous_prefix(snapshot: dict, rows: list[dict], minimum_groups: int = 25):
    anchor = snapshot["last_update_id"]
    groups: dict[tuple[int, int], dict] = {}
    conflicting_group = set()
    for row in rows:
        first_id, last_id = row.get("first_update_id"), row.get("last_update_id")
        timestamp = row.get("timestamp_ms")
        if (not isinstance(first_id, int) or isinstance(first_id, bool)
                or not isinstance(last_id, int) or isinstance(last_id, bool)
                or not isinstance(timestamp, int) or isinstance(timestamp, bool)
                or first_id < 0 or last_id < first_id):
            continue
        if last_id <= anchor:
            continue
        key = (first_id, last_id)
        if key in groups and groups[key]["timestamp_ms"] != timestamp:
            conflicting_group.add(key)
            continue
        group = groups.setdefault(key, {"timestamp_ms": timestamp, "rows": []})
        group["rows"].append(row)

    ordered = sorted(
        ((key, value) for key, value in groups.items() if key not in conflicting_group),
        key=lambda item: (item[0][1], item[0][0]),
    )
    previous_id = anchor
    previous_time = None
    selected = []
    seen_last_ids = {}
    for (first_id, last_id), group in ordered:
        if last_id <= previous_id:
            continue
        prior_first = seen_last_ids.get(last_id)
        if prior_first is not None and prior_first != first_id:
            break
        seen_last_ids[last_id] = first_id
        if not (first_id <= previous_id + 1 <= last_id):
            if selected:
                break
            continue
        event_time = group["timestamp_ms"]
        if previous_time is not None and event_time < previous_time:
            break
        selected.extend(group["rows"])
        previous_id = last_id
        previous_time = event_time
        if len(seen_last_ids) >= minimum_groups:
            # Count actual accepted groups, not all groups scanned.
            pass
        if len({(r["first_update_id"], r["last_update_id"]) for r in selected}) >= minimum_groups:
            return selected, previous_time
    return None, None


def _read_trades_after_book(path: Path, book_time_ms: int, max_window_ms: int = 30_000):
    selected = []
    parquet = pq.ParquetFile(path)
    columns = [
        "timestamp_ms", "exchange_ts", "exchange", "asset",
        "trade_id", "price", "quantity", "buyer_maker",
    ]
    end = book_time_ms + max_window_ms
    for batch in parquet.iter_batches(batch_size=100_000, columns=columns):
        for row in batch.to_pylist():
            timestamp = row.get("timestamp_ms")
            if (row.get("exchange") == "binance"
                    and row.get("asset") == "SOLUSDT"
                    and isinstance(timestamp, int) and not isinstance(timestamp, bool)
                    and book_time_ms <= timestamp <= end
                    and isinstance(row.get("buyer_maker"), bool)):
                selected.append(row)
    selected.sort(key=lambda row: row["timestamp_ms"])
    return selected


def test_real_solusdt_parquet_archive_replays_a_sequence_contiguous_l2_window():
    snapshot_path = DATA_DIR / "snapshots.parquet"
    depth_path = DATA_DIR / "depth.parquet"
    trades_path = DATA_DIR / "trades.parquet"
    for path in (snapshot_path, depth_path, trades_path):
        assert path.is_file(), f"missing archive input: {path}"
        assert path.stat().st_size > 0

    candidates = _read_snapshot_candidates(snapshot_path)
    assert candidates, "no valid SOLUSDT Binance snapshot groups found"
    depth_windows = _collect_depth_windows(depth_path, candidates)

    parquet_depth = pq.ParquetFile(depth_path)
    depth_sample = []
    depth_id_ranges = []
    for batch in parquet_depth.iter_batches(batch_size=100_000, columns=[
        "timestamp_ms", "exchange_ts", "exchange", "asset",
        "first_update_id", "last_update_id", "side", "price", "quantity"
    ]):
        for row in batch.to_pylist():
            if row.get("exchange") == "binance" and row.get("asset") == "SOLUSDT":
                if len(depth_sample) < 8:
                    depth_sample.append(row)
                if isinstance(row.get("first_update_id"), int) and isinstance(row.get("last_update_id"), int):
                    depth_id_ranges.append((row["first_update_id"], row["last_update_id"], row["timestamp_ms"]))
        if len(depth_sample) >= 8 and len(depth_id_ranges) > 10000:
            break
    print("DEPTH_SCHEMA", str(parquet_depth.schema_arrow), flush=True)
    print("DEPTH_SAMPLE", depth_sample, flush=True)
    depth_future_stats = [
        {"anchor": snap["last_update_id"], "snapshot_ts": snap["timestamp_ms"],
         "count": 0, "first": None, "last": None, "earliest_samples": []}
        for snap in candidates
    ]
    parquet_full = pq.ParquetFile(depth_path)
    for batch in parquet_full.iter_batches(batch_size=100_000, columns=[
        "timestamp_ms", "exchange", "asset", "first_update_id", "last_update_id"
    ]):
        for row in batch.to_pylist():
            if row.get("exchange") != "binance" or row.get("asset") != "SOLUSDT":
                continue
            first_id, last_id, timestamp = row.get("first_update_id"), row.get("last_update_id"), row.get("timestamp_ms")
            if not all(isinstance(x, int) and not isinstance(x, bool)
                       for x in (first_id, last_id, timestamp)):
                continue
            for stat in depth_future_stats:
                if last_id > stat["anchor"]:
                    stat["count"] += 1
                    if stat["first"] is None:
                        stat["first"] = {"timestamp_ms": timestamp, "first": first_id, "last": last_id}
                    stat["last"] = {"timestamp_ms": timestamp, "first": first_id, "last": last_id}
                    if len(stat["earliest_samples"]) < 3:
                        stat["earliest_samples"].append({"timestamp_ms": timestamp,
                                                         "first": first_id, "last": last_id})
    print("DEPTH_AFTER_ANCHOR_GLOBAL", depth_future_stats, flush=True)
    print("DEPTH_ID_RANGE", {
        "min_first": min((r[0] for r in depth_id_ranges), default=None),
        "max_last": max((r[1] for r in depth_id_ranges), default=None),
        "min_ts": min((r[2] for r in depth_id_ranges), default=None),
        "max_ts": max((r[2] for r in depth_id_ranges), default=None),
    }, flush=True)
    print("NONEMPTY_WINDOW_EXAMPLES", [
        {"index": i, "snapshot_anchor": candidates[i]["last_update_id"],
         "snapshot_ts": candidates[i]["timestamp_ms"], "rows": len(rows),
         "sample": rows[:8],
         "first_groups": sorted({
             (r.get("first_update_id"), r.get("last_update_id"))
             for r in rows
             if isinstance(r.get("first_update_id"), int)
             and isinstance(r.get("last_update_id"), int)
         }, key=lambda x: (x[1], x[0]))[:8]}
        for i, rows in enumerate(depth_windows) if rows
    ], flush=True)
    print("ARCHIVE_DIAGNOSTICS", {
        "snapshot_candidates": len(candidates),
        "snapshot_examples": [
            {"timestamp_ms": s["timestamp_ms"], "anchor": s["last_update_id"],
             "bid_levels": len(s["bids"]), "ask_levels": len(s["asks"])}
            for s in candidates[:12]
        ],
        "depth_rows_per_window": [len(rows) for rows in depth_windows],
        "depth_examples": [
            {k: row.get(k) for k in (
                "timestamp_ms", "exchange_ts", "exchange", "asset",
                "first_update_id", "last_update_id", "side", "price", "quantity"
            )}
            for row in (depth_windows[0][:10] if depth_windows else [])
        ],
    }, flush=True)

    chosen = None
    replay_statuses = []
    prefix_diagnostics = []
    for snapshot, depth_rows in zip(candidates, depth_windows):
        selected_depth, book_time = _find_contiguous_prefix(snapshot, depth_rows)
        if not selected_depth:
            groups = sorted({
                (row.get("first_update_id"), row.get("last_update_id"))
                for row in depth_rows if isinstance(row.get("first_update_id"), int)
                and isinstance(row.get("last_update_id"), int)
                and row.get("last_update_id") > snapshot["last_update_id"]
            }, key=lambda pair: (pair[1], pair[0]))
            prefix_diagnostics.append({
                "anchor": snapshot["last_update_id"],
                "window_rows": len(depth_rows),
                "groups_after_anchor": len(groups),
                "first_groups": groups[:8],
            })
            continue
        trades = _read_trades_after_book(trades_path, book_time)
        observed_at_ms = max(
            [snapshot["timestamp_ms"], book_time]
            + [row["timestamp_ms"] for row in trades]
        ) + 1
        result = analyze_crypto_lob_stream_archive(
            snapshot["bids"] + snapshot["asks"],
            selected_depth,
            trades,
            observed_at_ms=observed_at_ms,
            expected_market_context=MARKET_CONTEXT,
            max_age_ms=60_000,
            max_depth=1000,
        )
        replay_statuses.append({
            "anchor": snapshot["last_update_id"],
            "depth_count": len(selected_depth),
            "result_status": result.get("status"),
            "book_status": result.get("book", {}).get("status"),
            "events": result.get("book", {}).get("events_applied"),
            "rejected": result.get("archive_rejected"),
        })
        if (result.get("book", {}).get("status") == "available"
                and result.get("book", {}).get("sequence_continuity_verified") is True
                and result.get("book", {}).get("events_applied", 0) >= 25):
            chosen = (result, snapshot, selected_depth, trades)
            break

    print("PREFIX_DIAGNOSTICS", prefix_diagnostics[:12], flush=True)
    print("REPLAY_DIAGNOSTICS", replay_statuses[:12], flush=True)
    assert chosen is not None, (
        "no sequence-contiguous 25-event replay window could be reconstructed "
        "from the pinned public SOLUSDT archive"
    )
    result, snapshot, depth_rows, trades = chosen
    book = result["book"]
    assert book["last_update_id"] > snapshot["last_update_id"]
    assert book["ofi_event_count"] >= 25
    assert book["best_bid"] < book["best_ask"]
    assert result["archive_timestamp_basis"] == "timestamp_ms_local_receive"
    assert result["exchange_ts_used_for_alignment"] is False
    assert result["archive_market_verified"] is True
    print({
        "snapshot_anchor": snapshot["last_update_id"],
        "replayed_update_id": book["last_update_id"],
        "depth_rows": len(depth_rows),
        "update_groups": book["events_applied"],
        "trades": result["trade_count"],
        "ofi_events": book["ofi_event_count"],
        "book_status": book["status"],
        "overall_status": result["status"],
    })
