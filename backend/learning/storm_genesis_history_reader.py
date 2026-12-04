"""Read-only, point-in-time bridge from Genesis SQLite candles to lesson payloads.

No network, database writes, scoring or Radar mutations are performed here.
One source/venue stream feeds lessons 1-15; verified 1d data also exposes the Lesson 26 history contract.
Inverse contract units are withheld until verified base-volume conversion exists.
"""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Any

HISTORY_START_TS = 1420070400
TIMEFRAME_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "1d": 86400}
SUPPORTED_AVAILABILITY_MODELS = {
    "candle_close_utc",
    "exchange_candle_close_timestamp",
    "bar_close_from_execution_timestamp_proxy",
}
REQUIRED_COLUMNS = {
    "asset_id", "symbol", "timeframe", "candle_ts", "open", "high", "low",
    "close", "volume", "source", "venue", "market_type", "quote",
    "available_at", "availability_model", "trade_count", "buy_volume",
    "sell_volume", "buy_quantity", "sell_quantity", "buy_trade_count", "sell_trade_count", "quantity_unit",
}


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        try:
            parsed = int(value.strip(), 10)
        except (TypeError, ValueError, OverflowError):
            return None
        return parsed if parsed > 0 else None
    return None


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def _count(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
        if float(value) != parsed or parsed < 0:
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed


def _gap_report(bars: list[dict], interval_ms: int) -> list[dict]:
    gaps = []
    for previous, current in zip(bars, bars[1:]):
        delta = current["open_time_ms"] - previous["open_time_ms"]
        if delta != interval_ms:
            exact_gap = delta > interval_ms and delta % interval_ms == 0
            gaps.append({
                "after_ms": previous["open_time_ms"],
                "before_ms": current["open_time_ms"],
                "delta_ms": delta,
                "missing_intervals": delta // interval_ms - 1 if exact_gap else None,
                "reason": "missing_intervals" if exact_gap else "irregular_or_overlapping_interval",
            })
    return gaps


def load_historical_lesson_payload(
    db_path: str | Path,
    *,
    asset_id: str,
    timeframe: str,
    observed_at_ms: int,
    quote: str,
    market_type: str = "spot",
    source: str | None = None,
    venue: str | None = None,
    max_bars: int = 100_000,
    minimum_returns: int = 100,
) -> dict:
    """Load one provenance-pure closed OHLCV stream for Genesis lesson payloads.

    SQLite times are Unix seconds. Lesson inputs use UTC milliseconds and exclusive
    candle-close boundaries. Rows without an availability record, or unavailable
    at the requested historical observation time, are never passed to the lessons.
    """
    base = {
        "status": "invalid_request", "bars": [], "payload": None,
        "read_only": True, "real_orders_enabled": False,
        "affects_radar_membership": False, "affects_radar_order": False,
        "affects_radar_rank": False, "genesis_score": None, "verdict": "UNKNOWN",
        "lesson_execution_allowed": False,
    }
    path = Path(db_path)
    now = _positive_int(observed_at_ms)
    asset = asset_id.strip() if isinstance(asset_id, str) else ""
    quote_value = quote.strip().upper() if isinstance(quote, str) else ""
    market = market_type.strip().lower() if isinstance(market_type, str) else ""
    source_value = source.strip() if isinstance(source, str) and source.strip() else None
    venue_value = venue.strip().upper() if isinstance(venue, str) and venue.strip() else None
    limit = _positive_int(max_bars)
    min_returns = _positive_int(minimum_returns)
    if (
        now is None or not asset or not quote_value
        or timeframe not in TIMEFRAME_SECONDS
        or market not in {"spot", "linear", "inverse"}
        or limit is None or min_returns is None
    ):
        return {**base, "reason": "invalid_asset_market_timeframe_or_limits"}
    if market == "inverse":
        return {
            **base, "status": "unsupported_quantity_unit",
            "reason": "inverse_contract_volume_is_not_base_asset_volume",
            "required_quantity_unit": "base_asset",
            "actual_quantity_unit": "quote_contract_units",
        }
    if not path.is_file():
        return {**base, "status": "missing_database", "reason": "database_file_missing"}

    interval_ms = TIMEFRAME_SECONDS[timeframe] * 1000
    cutoff_seconds = now / 1000.0
    with sqlite3.connect(str(path)) as connection:
        connection.row_factory = sqlite3.Row
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "genesis_ohlcv" not in tables:
            return {**base, "status": "missing_history_table",
                    "reason": "genesis_ohlcv_table_missing"}
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(genesis_ohlcv)")
        }
        missing = sorted(REQUIRED_COLUMNS - columns)
        if missing:
            return {
                **base, "status": "availability_schema_missing",
                "reason": "run_availability_migration_before_lesson_read",
                "missing_columns": missing,
            }

        query = """
            SELECT asset_id,symbol,timeframe,candle_ts,open,high,low,close,volume,
                   source,venue,market_type,quote,available_at,availability_model,
                   trade_count,buy_volume,sell_volume,buy_quantity,sell_quantity,
                   buy_trade_count,sell_trade_count,quantity_unit
            FROM genesis_ohlcv
            WHERE asset_id=? AND timeframe=? AND quote=? AND market_type=?
              AND candle_ts>=? AND candle_ts<=?
        """
        params: list[Any] = [
            asset, timeframe, quote_value, market, HISTORY_START_TS, cutoff_seconds,
        ]
        if source_value is not None:
            query += " AND source=?"
            params.append(source_value)
        if venue_value is not None:
            query += " AND venue=?"
            params.append(venue_value)
        query += " ORDER BY source,venue,candle_ts"
        raw_rows = connection.execute(query, params).fetchall()

    if not raw_rows:
        return {
            **base, "status": "no_matching_history",
            "reason": "no_rows_for_exact_asset_market_quote_and_provenance",
            "asset_id": asset, "timeframe": timeframe,
            "quote": quote_value, "market_type": market,
            "source_filter": source_value, "venue_filter": venue_value,
        }

    streams: dict[tuple[str, str], list[sqlite3.Row]] = {}
    missing_by_stream: dict[tuple[str, str], int] = {}
    missing_unattributed = 0
    not_yet_available = 0
    for row in raw_rows:
        row_source = str(row["source"] or "").strip()
        row_venue = str(row["venue"] or "").strip().upper()
        if not row_source or not row_venue:
            missing_unattributed += 1
            continue
        stream_key = (row_source, row_venue)
        available = _finite(row["available_at"])
        model = str(row["availability_model"] or "").strip().lower()
        if available is None or model not in SUPPORTED_AVAILABILITY_MODELS:
            missing_by_stream[stream_key] = missing_by_stream.get(stream_key, 0) + 1
            continue
        if available > cutoff_seconds:
            not_yet_available += 1
            continue
        streams.setdefault(stream_key, []).append(row)

    if not streams:
        return {
            **base, "status": "no_point_in_time_rows",
            "reason": "no_rows_have_verified_availability_at_observation_cutoff",
            "rows_examined": len(raw_rows),
            "rows_not_yet_available": not_yet_available,
            "rows_missing_availability": sum(missing_by_stream.values()) + missing_unattributed,
        }

    # Never concatenate providers or venues. Select one stream only, with
    # deterministic source/venue tie-breaks when the caller omits either filter.
    selected_key = sorted(
        streams, key=lambda key: (-len(streams[key]), key[0], key[1])
    )[0]
    selected_rows = streams[selected_key][-limit:]
    selected_missing_availability = missing_by_stream.get(selected_key, 0)
    missing_availability_total = sum(missing_by_stream.values()) + missing_unattributed
    bars: list[dict] = []
    issues: list[dict] = []
    seen_open_times = set()
    symbols = set()
    for row in selected_rows:
        line_ts = _finite(row["candle_ts"])
        available_seconds = _finite(row["available_at"])
        if line_ts is None or available_seconds is None:
            issues.append({"reason": "invalid_candle_or_availability_timestamp"})
            continue
        open_ms = int(round(line_ts * 1000))
        available_ms = int(round(available_seconds * 1000))
        if open_ms <= 0 or open_ms % interval_ms != 0:
            issues.append({"open_time_ms": open_ms, "reason": "unaligned_candle_timestamp"})
            continue
        close_ms = open_ms + interval_ms
        if available_ms < close_ms or available_ms > now:
            issues.append({"open_time_ms": open_ms, "reason": "invalid_point_in_time_availability"})
            continue

        symbol = str(row["symbol"] or "").strip().upper()
        if not symbol:
            issues.append({"open_time_ms": open_ms, "reason": "symbol_missing"})
            continue
        if row["quantity_unit"] != "base_asset":
            issues.append({
                "open_time_ms": open_ms,
                "reason": "market_quantity_unit_mismatch",
                "quantity_unit": row["quantity_unit"],
            })
            continue

        op, high, low, close = (
            _finite(row[key]) for key in ("open", "high", "low", "close")
        )
        volume = _finite(row["volume"])
        if (
            None in (op, high, low, close, volume)
            or min(op, high, low, close) <= 0 or volume < 0
            or high < max(op, close, low) or low > min(op, close, high)
        ):
            issues.append({"open_time_ms": open_ms, "reason": "invalid_ohlc_or_base_volume"})
            continue
        if open_ms in seen_open_times:
            issues.append({"open_time_ms": open_ms, "reason": "duplicate_candle_timestamp"})
            continue

        trade_count = _count(row["trade_count"])
        buy_count = _count(row["buy_trade_count"])
        sell_count = _count(row["sell_trade_count"])
        buy_volume = _finite(row["buy_volume"]) if row["buy_volume"] is not None else None
        sell_volume = _finite(row["sell_volume"]) if row["sell_volume"] is not None else None
        side_volume_present = row["buy_volume"] is not None or row["sell_volume"] is not None
        if side_volume_present and (
            buy_volume is None or sell_volume is None
            or buy_volume < 0 or sell_volume < 0
            or not math.isclose(
                buy_volume + sell_volume, volume,
                rel_tol=1e-10, abs_tol=1e-12,
            )
        ):
            issues.append({"open_time_ms": open_ms, "reason": "side_volume_mismatch"})
            continue

        buy_quantity = _finite(row["buy_quantity"]) if row["buy_quantity"] is not None else None
        sell_quantity = _finite(row["sell_quantity"]) if row["sell_quantity"] is not None else None
        side_quantity_present = row["buy_quantity"] is not None or row["sell_quantity"] is not None
        if side_quantity_present and (
            buy_quantity is None or sell_quantity is None
            or buy_quantity < 0 or sell_quantity < 0
            or not math.isclose(
                buy_quantity + sell_quantity, volume,
                rel_tol=1e-10, abs_tol=1e-12,
            )
        ):
            issues.append({"open_time_ms": open_ms, "reason": "side_quantity_mismatch"})
            continue
        if side_quantity_present and side_volume_present and (
            not math.isclose(buy_quantity, buy_volume, rel_tol=1e-10, abs_tol=1e-12)
            or not math.isclose(sell_quantity, sell_volume, rel_tol=1e-10, abs_tol=1e-12)
        ):
            issues.append({"open_time_ms": open_ms, "reason": "side_volume_quantity_mismatch"})
            continue

        side_count_present = row["buy_trade_count"] is not None or row["sell_trade_count"] is not None
        if side_count_present and (
            buy_count is None or sell_count is None or trade_count is None
            or buy_count + sell_count != trade_count
        ):
            issues.append({"open_time_ms": open_ms, "reason": "side_trade_count_mismatch"})
            continue
        if row["trade_count"] is not None and trade_count is None:
            issues.append({"open_time_ms": open_ms, "reason": "invalid_trade_count"})
            continue

        symbols.add(symbol)
        seen_open_times.add(open_ms)
        bars.append({
            "open_time_ms": open_ms, "close_time_ms": close_ms,
            "available_at_ms": available_ms,
            "open": op, "high": high, "low": low, "close": close,
            "volume": volume, "trade_count": trade_count,
            "taker_buy_base_volume": buy_volume,
            "taker_sell_base_volume": sell_volume,
            "buy_trade_count": buy_count, "sell_trade_count": sell_count,
            "quantity_unit": "base_asset",
            "source": selected_key[0], "venue": selected_key[1],
            "market_type": market, "quote": quote_value,
            "symbol": symbol, "asset_id": asset,
            "availability_model": str(row["availability_model"]),
            "evidence_id": (
                f"genesis-candle:{asset}:{selected_key[0]}:{selected_key[1]}:"
                f"{timeframe}:{open_ms}"
            ),
        })

    if len(symbols) > 1:
        return {
            **base, "status": "mixed_symbol_stream",
            "reason": "one_source_venue_stream_contains_multiple_symbols",
            "symbols": sorted(symbols), "source": selected_key[0],
            "venue": selected_key[1],
        }
    bars.sort(key=lambda item: item["open_time_ms"])
    if not bars:
        return {
            **base, "status": "invalid_history",
            "reason": "selected_stream_has_no_valid_base_quantity_bars",
            "rejected_rows": len(issues), "issues_sample": issues[:100],
        }

    gaps = _gap_report(bars, interval_ms)
    selected_symbol = bars[0]["symbol"]
    latest_available_ms = max(item["available_at_ms"] for item in bars)
    latest_close_ms = bars[-1]["close_time_ms"]
    metadata_source = selected_key[0]
    metadata_lessons = {}
    for lesson_id in (2, 3, 4, 5, 6, 7, 15):
        metadata_lessons[str(lesson_id)] = {
            "source_id": metadata_source,
            "source_ids": [metadata_source],
            "observed_at_ms": latest_available_ms,
            "available_at_ms": latest_available_ms,
        }

    payload_bars = [
        {
            "open_time_ms": item["open_time_ms"],
            "close_time_ms": item["close_time_ms"],
            "open": item["open"], "high": item["high"],
            "low": item["low"], "close": item["close"],
            "volume": item["volume"], "trade_count": item["trade_count"],
            "taker_buy_base_volume": item["taker_buy_base_volume"],
            "taker_sell_base_volume": item["taker_sell_base_volume"],
            "buy_trade_count": item["buy_trade_count"],
            "sell_trade_count": item["sell_trade_count"],
        }
        for item in bars
    ]
    engine_payload = {
        "observed_at_ms": now,
        "foundation_payload": {
            "bars": payload_bars, "interval_ms": interval_ms,
            "minimum_returns": min_returns,
        },
        "context_payload": {
            "bars": payload_bars, "expected_interval_ms": interval_ms,
        },
        "advanced_payload": {
            "bars": payload_bars, "expected_interval_ms": interval_ms,
        },
        "lesson_evidence_metadata": metadata_lessons,
        "history_input_metadata": {
            "asset_id": asset, "symbol": selected_symbol,
            "timeframe": timeframe, "interval_ms": interval_ms,
            "quote": quote_value, "market_type": market,
            "quantity_unit": "base_asset",
            "source_id": metadata_source, "venue": selected_key[1],
            "bar_count": len(bars),
            "first_open_time_ms": bars[0]["open_time_ms"],
            "last_open_time_ms": bars[-1]["open_time_ms"],
            "last_close_time_ms": latest_close_ms,
            "latest_available_at_ms": latest_available_ms,
            "observed_at_ms": now,
            "availability_models": sorted({item["availability_model"] for item in bars}),
            "receive_time_available": False,
            "rows_examined": len(raw_rows),
            "rows_not_yet_available": not_yet_available,
            "rows_missing_availability": selected_missing_availability,
            "rows_rejected": len(issues),
            "gaps": gaps, "gap_count": len(gaps),
            "point_in_time_filter_applied": True,
            "source_venue_mixing": False,
            "live_network_used": False,
        },
    }
    status = "available" if not gaps and not issues and not selected_missing_availability else "partial"
    if timeframe == "1d" and status == "available":
        engine_payload["lesson26_daily_history"] = {
            "status": "available",
            "source_id": metadata_source,
            "timeframe": "1d",
            "available_at_ms": latest_available_ms,
            "live_network_used": False,
            "source_venue_mixing": False,
            "point_in_time_filter_applied": True,
            "evidence_identity_mode": (
                "derived_from_verified_source_venue_asset_timeframe_open_time"
            ),
            "bars": [
                {
                    "evidence_id": item["evidence_id"],
                    "open_time_ms": item["open_time_ms"],
                    "close_time_ms": item["close_time_ms"],
                    "available_at_ms": item["available_at_ms"],
                    "open": item["open"], "high": item["high"],
                    "low": item["low"], "close": item["close"],
                }
                for item in bars
            ],
        }
    return {
        **base, "status": status, "bars": bars,
        "payload": engine_payload if status == "available" else None,
        "lesson_execution_allowed": status == "available",
        "history_input_metadata": engine_payload["history_input_metadata"],
        "source_id": metadata_source, "venue": selected_key[1],
        "symbol": selected_symbol, "asset_id": asset,
        "quote": quote_value, "market_type": market,
        "timeframe": timeframe, "interval_ms": interval_ms,
        "bar_count": len(bars), "rejected_rows": len(issues),
        "rows_not_yet_available": not_yet_available,
        "rows_missing_availability": selected_missing_availability,
        "rows_missing_availability_across_unselected_streams": missing_availability_total - selected_missing_availability,
        "gaps": gaps, "gap_count": len(gaps),
        "latest_available_at_ms": latest_available_ms,
        "issues_sample": issues[:100],
    }
