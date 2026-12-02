"""Offline normalizer for Kraken's public historical OHLCVT CSV archives.

No network calls are made. Kraken files have no header and seven fields:
timestamp, open, high, low, close, volume, trades.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import zipfile
from datetime import datetime, timezone
from pathlib import Path

INTERVAL_SECONDS = {
    "1m": 60, "5m": 300, "15m": 900, "30m": 1800,
    "1h": 3600, "4h": 14400, "12h": 43200, "1d": 86400,
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _open_csv(path: Path, member: str | None):
    if path.suffix.lower() != ".zip":
        return path.open("r", encoding="utf-8-sig", newline=""), None
    archive = zipfile.ZipFile(path)
    candidates = [n for n in archive.namelist()
                  if not n.endswith("/") and n.lower().endswith(".csv")]
    if member is not None:
        if member not in candidates:
            archive.close()
            raise ValueError("zip_member_not_found")
        selected = member
    elif len(candidates) == 1:
        selected = candidates[0]
    else:
        archive.close()
        raise ValueError("zip_member_required_when_not_exactly_one_csv")
    return io.TextIOWrapper(archive.open(selected), encoding="utf-8-sig", newline=""), archive


def normalize_kraken_ohlcvt(
    input_path, output_csv, *, asset_id: str, symbol: str, quote: str,
    timeframe: str, venue: str = "KRAKEN", zip_member: str | None = None,
    start_date: str = "2015-01-01",
) -> dict:
    source_path, output_path = Path(input_path), Path(output_csv)
    if not source_path.is_file():
        raise FileNotFoundError(str(source_path))
    if timeframe not in INTERVAL_SECONDS:
        raise ValueError("unsupported_timeframe")
    for key, value in (("asset_id", asset_id), ("symbol", symbol),
                       ("quote", quote), ("venue", venue)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key}_required")
    try:
        start = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        start_ts = start.astimezone(timezone.utc).timestamp()
    except ValueError as exc:
        raise ValueError("invalid_start_date") from exc

    interval = INTERVAL_SECONDS[timeframe]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    read = written = skipped = rejected = 0
    seen, issues = set(), []
    first_ts = last_ts = None
    source, archive = _open_csv(source_path, zip_member)
    try:
        with source, output_path.open("w", encoding="utf-8", newline="") as out:
            fields = ["asset_id", "symbol", "timestamp", "open", "high", "low",
                      "close", "volume", "trade_count", "source", "venue", "market_type",
                      "quote", "timeframe", "available_at", "availability_model"]
            writer = csv.DictWriter(out, fieldnames=fields)
            writer.writeheader()
            for line, row in enumerate(csv.reader(source), 1):
                if not row or row[0].strip().startswith("#"):
                    continue
                read += 1
                try:
                    if len(row) != 7:
                        raise ValueError("expected_7_columns")
                    raw_ts = float(row[0])
                    o, h, low, close, volume = (float(row[i]) for i in (1, 2, 3, 4, 5))
                    trades = float(row[6])
                    if not math.isfinite(raw_ts) or raw_ts <= 0 or not all(
                        math.isfinite(v) for v in (o, h, low, close, volume)
                    ):
                        raise ValueError("non_finite_value")
                    if not raw_ts.is_integer():
                        raise ValueError("timestamp_must_be_integer_epoch_seconds")
                    if min(o, h, low, close) <= 0 or h < max(o, close, low) or low > min(o, close, h):
                        raise ValueError("invalid_ohlc")
                    if volume < 0 or not math.isfinite(trades) or trades < 0 or not trades.is_integer():
                        raise ValueError("invalid_volume_or_trade_count")
                    ts = int(raw_ts)
                    if ts < start_ts:
                        skipped += 1
                        continue
                    if ts % interval:
                        raise ValueError("timestamp_not_aligned_to_timeframe")
                    if ts in seen:
                        raise ValueError("duplicate_candle_timestamp")
                    seen.add(ts)
                    writer.writerow({
                        "asset_id": asset_id.strip(), "symbol": symbol.strip().upper(),
                        "timestamp": ts, "open": o, "high": h, "low": low,
                        "close": close, "volume": volume, "trade_count": int(trades),
                        "source": "kraken_ohlcvt_archive", "venue": venue.strip().upper(),
                        "market_type": "spot", "quote": quote.strip().upper(),
                        "timeframe": timeframe, "available_at": ts + interval,
                        "availability_model": "candle_close_utc",
                    })
                    written += 1
                    first_ts = ts if first_ts is None else min(first_ts, ts)
                    last_ts = ts if last_ts is None else max(last_ts, ts)
                except (ValueError, TypeError, OverflowError) as exc:
                    rejected += 1
                    issues.append({"line": line, "issue": str(exc), "row": row[:10]})
    finally:
        if archive is not None:
            archive.close()

    report = {
        "schema_version": "storm-genesis-normalized-ohlcv-v1",
        "provider": "kraken_ohlcvt_archive",
        "input_file": source_path.name, "input_sha256": _sha256(source_path),
        "output_file": output_path.name, "output_sha256": _sha256(output_path),
        "asset_id": asset_id.strip(), "symbol": symbol.strip().upper(),
        "quote": quote.strip().upper(), "venue": venue.strip().upper(),
        "market_type": "spot", "timeframe": timeframe, "start_date": start_date,
        "rows_read": read, "rows_written": written, "rows_skipped_before_start": skipped,
        "rows_rejected": rejected, "first_candle_ts": first_ts, "last_candle_ts": last_ts,
        "availability_model": "candle_close_utc", "live_network_used": False,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "issues_sample": issues[:100],
    }
    manifest = output_path.with_suffix(output_path.suffix + ".manifest.json")
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report



def _binance_epoch_seconds(raw_value: str) -> tuple[float, float]:
    """Return epoch seconds and source precision quantum in seconds."""
    raw = float(raw_value)
    if not math.isfinite(raw) or raw < 0:
        raise ValueError("invalid_binance_timestamp")
    if raw >= 100_000_000_000_000:
        return raw / 1_000_000, 0.000001
    if raw >= 100_000_000_000:
        return raw / 1_000, 0.001
    return raw, 1.0


def normalize_binance_vision_klines(
    input_path, output_csv, *, asset_id: str, symbol: str, quote: str,
    timeframe: str, market_type: str = "spot", zip_member: str | None = None,
    start_date: str = "2015-01-01",
) -> dict:
    """Normalize Binance Vision's headerless 12-column kline CSV (CSV or ZIP)."""
    source_path, output_path = Path(input_path), Path(output_csv)
    if not source_path.is_file():
        raise FileNotFoundError(str(source_path))
    if timeframe not in INTERVAL_SECONDS:
        raise ValueError("unsupported_timeframe")
    if market_type not in {"spot", "linear", "inverse"}:
        raise ValueError("unsupported_market_type")
    for key, value in (("asset_id", asset_id), ("symbol", symbol), ("quote", quote)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key}_required")
    try:
        start = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        start_ts = start.astimezone(timezone.utc).timestamp()
    except ValueError as exc:
        raise ValueError("invalid_start_date") from exc

    interval = INTERVAL_SECONDS[timeframe]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    read = written = skipped = rejected = 0
    seen, issues = set(), []
    first_ts = last_ts = None
    source, archive = _open_csv(source_path, zip_member)
    try:
        with source, output_path.open("w", encoding="utf-8", newline="") as out:
            fields = ["asset_id", "symbol", "timestamp", "open", "high", "low",
                      "close", "volume", "trade_count", "source", "venue", "market_type",
                      "quote", "timeframe", "available_at", "availability_model"]
            writer = csv.DictWriter(out, fieldnames=fields)
            writer.writeheader()
            for line, row in enumerate(csv.reader(source), 1):
                if not row:
                    continue
                read += 1
                try:
                    if len(row) != 12:
                        raise ValueError("expected_12_columns")
                    ts, _ = _binance_epoch_seconds(row[0])
                    close_ts, close_quantum = _binance_epoch_seconds(row[6])
                    o, h, low, close, volume = (float(row[i]) for i in (1, 2, 3, 4, 5))
                    trades = float(row[8])
                    if not all(math.isfinite(v) for v in (o, h, low, close, volume)):
                        raise ValueError("non_finite_ohlcv")
                    if min(o, h, low, close) <= 0 or h < max(o, close, low) or low > min(o, close, h):
                        raise ValueError("invalid_ohlc")
                    if volume < 0 or not math.isfinite(trades) or trades < 0 or not trades.is_integer() or close_ts < ts or close_ts - ts >= interval:
                        raise ValueError("invalid_volume_or_candle_bounds")
                    if ts < start_ts:
                        skipped += 1
                        continue
                    if abs((ts / interval) - round(ts / interval)) > 1e-7:
                        raise ValueError("timestamp_not_aligned_to_timeframe")
                    key = round(ts, 6)
                    if key in seen:
                        raise ValueError("duplicate_candle_timestamp")
                    seen.add(key)
                    writer.writerow({
                        "asset_id": asset_id.strip(), "symbol": symbol.strip().upper(),
                        "timestamp": ts, "open": o, "high": h, "low": low,
                        "close": close, "volume": volume, "trade_count": int(trades),
                        "source": "binance_vision", "venue": "BINANCE",
                        "market_type": market_type, "quote": quote.strip().upper(),
                        "timeframe": timeframe, "available_at": close_ts + close_quantum,
                        "availability_model": "exchange_candle_close_timestamp",
                    })
                    written += 1
                    first_ts = ts if first_ts is None else min(first_ts, ts)
                    last_ts = ts if last_ts is None else max(last_ts, ts)
                except (ValueError, TypeError, OverflowError) as exc:
                    rejected += 1
                    issues.append({"line": line, "issue": str(exc), "row": row[:12]})
    finally:
        if archive is not None:
            archive.close()

    report = {
        "schema_version": "storm-genesis-normalized-ohlcv-v1",
        "provider": "binance_vision", "input_file": source_path.name,
        "input_sha256": _sha256(source_path), "output_file": output_path.name,
        "output_sha256": _sha256(output_path), "asset_id": asset_id.strip(),
        "symbol": symbol.strip().upper(), "quote": quote.strip().upper(),
        "venue": "BINANCE", "market_type": market_type, "timeframe": timeframe,
        "start_date": start_date, "rows_read": read, "rows_written": written,
        "rows_skipped_before_start": skipped, "rows_rejected": rejected,
        "first_candle_ts": first_ts, "last_candle_ts": last_ts,
        "availability_model": "exchange_candle_close_timestamp",
        "live_network_used": False, "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "issues_sample": issues[:100],
    }
    manifest = output_path.with_suffix(output_path.suffix + ".manifest.json")
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report

def main():
    parser = argparse.ArgumentParser(description="Normalize offline Kraken and Binance historical archives")
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--asset-id", required=True)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--quote", required=True)
    parser.add_argument("--timeframe", required=True, choices=sorted(INTERVAL_SECONDS))
    parser.add_argument("--venue", default="KRAKEN")
    parser.add_argument("--zip-member")
    parser.add_argument("--start-date", default="2015-01-01")
    args = parser.parse_args()
    report = normalize_kraken_ohlcvt(
        args.input, args.output, asset_id=args.asset_id, symbol=args.symbol,
        quote=args.quote, timeframe=args.timeframe, venue=args.venue,
        zip_member=args.zip_member, start_date=args.start_date,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
