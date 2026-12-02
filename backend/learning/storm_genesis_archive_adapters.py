"""Offline adapters for free historical market archives used by Storm Genesis.

No downloader or live endpoint is included. Files must be acquired by the operator
and imported from disk. Every normalized row carries a row-level availability time.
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
    "30m": 1800, "1h": 3600, "4h": 14400, "12h": 43200, "1d": 86400,
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _open_text(path: Path, member: str | None = None):
    if path.suffix.lower() == ".zip":
        archive = zipfile.ZipFile(path)
        candidates = [name for name in archive.namelist()
                      if not name.endswith("/") and name.lower().endswith(".csv")]
        if member:
            if member not in candidates:
                archive.close()
                raise ValueError("zip_member_not_found")
            selected = member
        else:
            if len(candidates) != 1:
                archive.close()
                raise ValueError("zip_member_required_when_not_exactly_one_csv")
            selected = candidates[0]
        raw = archive.open(selected, "r")
        wrapper = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
        return wrapper, archive
    return path.open("r", encoding="utf-8-sig", newline=""), None


def normalize_kraken_ohlcvt(
    input_path,
    output_csv,
    *,
    asset_id: str,
    symbol: str,
    quote: str,
    timeframe: str,
    venue: str = "KRAKEN",
    zip_member: str | None = None,
    start_date: str = "2015-01-01",
) -> dict:
    """Convert Kraken's headerless 7-column OHLCVT archive into Genesis CSV.

    Timestamp is the candle start in Unix seconds. available_at is conservatively
    set to candle close (start + interval).
    """
    source_path = Path(input_path)
    output_path = Path(output_csv)
    if not source_path.is_file():
        raise FileNotFoundError(str(source_path))
    if timeframe not in INTERVAL_SECONDS:
        raise ValueError("unsupported_timeframe")
    for name, value in (("asset_id", asset_id), ("symbol", symbol), ("quote", quote), ("venue", venue)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name}_required")
    try:
        parsed_start = datetime.fromisoformat(start_date.replace("Z", "+00:00"))\n        if parsed_start.tzinfo is None:\n            parsed_start = parsed_start.replace(tzinfo=timezone.utc)\n        start_ts = parsed_start.astimezone(timezone.utc).timestamp()
    except ValueError as exc:
        raise ValueError("invalid_start_date") from exc

    interval = INTERVAL_SECONDS[timeframe]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rows_read = rows_written = rows_skipped_before_start = rows_rejected = 0
    seen = set()
    first_ts = last_ts = None
    issues = []

    source, archive = _open_text(source_path, zip_member)
    try:
        with source, output_path.open("w", encoding="utf-8", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=[
                "asset_id", "symbol", "timestamp", "open", "high", "low", "close",
                "volume", "source", "venue", "market_type", "quote", "timeframe",
                "available_at", "availability_model",
            ])
            writer.writeheader()
            reader = csv.reader(source)
            for line_number, row in enumerate(reader, 1):
                if not row or row[0].strip().startswith("#"):
                    continue
                rows_read += 1
                try:
                    if len(row) != 8:
                        raise ValueError("expected_8_columns")
                    ts = float(row[0])
                    values = [float(row[index]) for index in (1, 2, 3, 4, 5)]
                    o, h, low, close, volume = values
                    if not math.isfinite(ts) or ts <= 0 or any(not math.isfinite(v) for v in values):
                        raise ValueError("non_finite_value")
                    if min(o, h, low, close) <= 0 or h < max(o, close, low) or low > min(o, close, h):
                        raise ValueError("invalid_ohlc")
                    if volume < 0:
                        raise ValueError("negative_volume")
                    ts = int(ts)
                    if ts < start_ts:
                        rows_skipped_before_start += 1
                        continue
                    if ts % interval:
                        raise ValueError("timestamp_not_aligned_to_timeframe")
                    if ts in seen:
                        raise ValueError("duplicate_candle_timestamp")
                    seen.add(ts)
                    available_at = ts + interval
                    writer.writerow({
                        "asset_id": asset_id.strip(), "symbol": symbol.strip().upper(),
                        "timestamp": ts, "open": o, "high": h, "low": low, "close": close,
                        "volume": volume, "source": "kraken_ohlcvt_archive",
                        "venue": venue.strip().upper(), "market_type": "spot",
                        "quote": quote.strip().upper(), "timeframe": timeframe,
                        "available_at": available_at, "availability_model": "candle_close_utc",
                    })
                    rows_written += 1
                    first_ts = ts if first_ts is None else min(first_ts, ts)
                    last_ts = ts if last_ts is None else max(last_ts, ts)
                except (ValueError, TypeError, OverflowError) as exc:
                    rows_rejected += 1
                    issues.append({"line": line_number, "issue": str(exc), "row": row[:12]})
    finally:
        if archive is not None:
            archive.close()

    report = {
        "schema_version": "storm-genesis-normalized-ohlcv-v1",
        "provider": "kraken_ohlcvt_archive",
        "input_file": source_path.name,
        "input_sha256": _sha256(source_path),
        "output_file": output_path.name,
        "output_sha256": _sha256(output_path),
        "asset_id": asset_id.strip(), "symbol": symbol.strip().upper(),
        "quote": quote.strip().upper(), "venue": venue.strip().upper(),
        "market_type": "spot", "timeframe": timeframe,
        "start_date": start_date, "rows_read": rows_read,
        "rows_written": rows_written, "rows_skipped_before_start": rows_skipped_before_start,
        "rows_rejected": rows_rejected, "first_candle_ts": first_ts,
        "last_candle_ts": last_ts, "availability_model": "candle_close_utc",
        "live_network_used": False, "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "issues_sample": issues[:100],
    }
    manifest_path = output_path.with_suffix(output_path.suffix + ".manifest.json")
    manifest_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description="Normalize offline Kraken OHLCVT archive for Storm Genesis")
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
    result = normalize_kraken_ohlcvt(
        args.input, args.output, asset_id=args.asset_id, symbol=args.symbol,
        quote=args.quote, timeframe=args.timeframe, venue=args.venue,
        zip_member=args.zip_member, start_date=args.start_date,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
