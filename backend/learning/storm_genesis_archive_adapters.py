"""Offline normalizer for Kraken's public historical OHLCVT CSV archives.

No network calls are made. Kraken files have no header and seven fields:
timestamp, open, high, low, close, volume, trades.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import gzip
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
    parser = argparse.ArgumentParser(
        description="Normalize offline Kraken OHLCVT or Bybit public trade archives"
    )
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--provider", choices=("kraken", "bybit"), default="kraken")
    parser.add_argument("--asset-id", required=True)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--quote", required=True)
    parser.add_argument("--timeframe", choices=sorted(INTERVAL_SECONDS))
    parser.add_argument("--market-type", choices=("spot", "linear", "inverse"))
    parser.add_argument("--venue", default="KRAKEN")
    parser.add_argument("--zip-member")
    parser.add_argument("--start-date", default="2015-01-01")
    args = parser.parse_args()

    if args.provider == "bybit":
        if not args.market_type:
            parser.error("--market-type is required when --provider bybit")
        report = normalize_bybit_public_trades(
            args.input, args.output, asset_id=args.asset_id, symbol=args.symbol,
            quote=args.quote, market_type=args.market_type, start_date=args.start_date,
        )
    else:
        if not args.timeframe:
            parser.error("--timeframe is required when --provider kraken")
        report = normalize_kraken_ohlcvt(
            args.input, args.output, asset_id=args.asset_id, symbol=args.symbol,
            quote=args.quote, timeframe=args.timeframe, venue=args.venue,
            zip_member=args.zip_member, start_date=args.start_date,
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))

def normalize_bybit_public_trades(
    input_path, output_csv, *, asset_id: str, symbol: str, quote: str,
    market_type: str, start_date: str = "2015-01-01",
) -> dict:
    """Normalize a manually acquired Bybit public trade archive (CSV or CSV.GZ).

    Linear/inverse archives use decimal Unix seconds and the 10-column trade
    schema; spot archives use Unix milliseconds and the 5-column spot schema.
    The adapter never downloads data and never assumes receive-time timestamps.
    """
    source_path, output_path = Path(input_path), Path(output_csv)
    if not source_path.is_file():
        raise FileNotFoundError(str(source_path))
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

    opener = gzip.open if source_path.name.lower().endswith(".gz") else open
    output_path.parent.mkdir(parents=True, exist_ok=True)
    read = written = skipped = rejected = 0
    issues = []
    first_ts = last_ts = None
    expected_symbol = symbol.strip().upper()

    with opener(source_path, "rt", encoding="utf-8-sig", newline="") as stream, \
            output_path.open("w", encoding="utf-8", newline="") as out:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError("bybit_header_required")
        original_headers = reader.fieldnames
        header_map = {name.strip().lower(): name for name in original_headers if name}
        if len(header_map) != len(original_headers):
            raise ValueError("duplicate_or_empty_bybit_header")
        if market_type in {"linear", "inverse"}:
            required = {"timestamp", "symbol", "side", "size", "price", "trdmatchid"}
            if not required.issubset(header_map):
                raise ValueError("invalid_bybit_derivatives_trade_header")
            timestamp_unit = "seconds"
        else:
            required = {"id", "timestamp", "price", "volume", "side"}
            if not required.issubset(header_map):
                raise ValueError("invalid_bybit_spot_trade_header")
            timestamp_unit = "milliseconds"

        fields = [
            "trade_id", "asset_id", "symbol", "timestamp", "available_at",
            "price", "quantity", "quantity_unit", "side", "source", "venue",
            "market_type", "quote", "availability_model", "source_row_number",
        ]
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        for line, raw in enumerate(reader, 2):
            read += 1
            try:
                row = {key: (raw.get(column) or "").strip()
                       for key, column in header_map.items()}
                row_symbol = expected_symbol if market_type == "spot" else row["symbol"].upper()
                if row_symbol != expected_symbol:
                    raise ValueError("symbol_mismatch")
                side = row["side"].lower()
                if side not in {"buy", "sell"}:
                    raise ValueError("invalid_taker_side")
                price = float(row["price"])
                quantity = float(row["volume"] if market_type == "spot" else row["size"])
                raw_time = float(row["timestamp"])
                if not all(math.isfinite(v) for v in (price, quantity, raw_time)):
                    raise ValueError("non_finite_trade_value")
                if price <= 0 or quantity <= 0 or raw_time <= 0:
                    raise ValueError("non_positive_trade_value")
                if timestamp_unit == "milliseconds" and not raw_time.is_integer():
                    raise ValueError("spot_timestamp_must_be_integer_milliseconds")
                timestamp = raw_time / 1000.0 if timestamp_unit == "milliseconds" else raw_time
                if timestamp < start_ts:
                    skipped += 1
                    continue
                trade_id = row["id"] if market_type == "spot" else row["trdmatchid"]
                if not trade_id:
                    raise ValueError("trade_id_required")
                quantity_unit = (
                    "base_asset" if market_type in {"spot", "linear"}
                    else "quote_contract_units"
                )
                writer.writerow({
                    "trade_id": trade_id,
                    "asset_id": asset_id.strip(),
                    "symbol": expected_symbol,
                    "timestamp": timestamp,
                    "available_at": timestamp,
                    "price": price,
                    "quantity": quantity,
                    "quantity_unit": quantity_unit,
                    "side": side,
                    "source": "bybit_public_trade_archive",
                    "venue": "BYBIT",
                    "market_type": market_type,
                    "quote": quote.strip().upper(),
                    "availability_model": "execution_timestamp_proxy_not_receive_time",
                    "source_row_number": line,
                })
                written += 1
                first_ts = timestamp if first_ts is None else min(first_ts, timestamp)
                last_ts = timestamp if last_ts is None else max(last_ts, timestamp)
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                rejected += 1
                if len(issues) < 100:
                    issues.append({"line": line, "issue": str(exc)})

    report = {
        "schema_version": "storm-genesis-normalized-trades-v1",
        "provider": "bybit_public_archive",
        "dataset": f"{market_type}_trades",
        "input_file": source_path.name,
        "input_sha256": _sha256(source_path),
        "output_file": output_path.name,
        "output_sha256": _sha256(output_path),
        "asset_id": asset_id.strip(),
        "symbol": expected_symbol,
        "quote": quote.strip().upper(),
        "venue": "BYBIT",
        "market_type": market_type,
        "timestamp_unit_in_source": timestamp_unit,
        "rows_read": read,
        "rows_written": written,
        "rows_skipped_before_start": skipped,
        "rows_rejected": rejected,
        "coverage_start_ts": first_ts,
        "coverage_end_ts": last_ts,
        "availability_model": "execution_timestamp_proxy_not_receive_time",
        "receive_time_available": False,
        "deduplication_performed": False,
        "live_network_used": False,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "issues_sample": issues,
    }
    manifest = output_path.with_suffix(output_path.suffix + ".manifest.json")
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report



if __name__ == "__main__":
    main()
