from __future__ import annotations

import csv
import hashlib
import io
import math
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

from backend.learning.storm_genesis_context import run_context\nfrom backend.learning.storm_genesis_market_dynamics import analyze_cross_sectional_strength


S3_ENDPOINT = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
ARCHIVE_BASE = "https://data.binance.vision/"
SNAPSHOT_DAY = "2026-11-23"
PREVIOUS_DAY = "2026-11-22"
S3_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}


def _list_all_spot_symbol_prefixes():
    prefixes = []
    token = None
    pages = 0
    while True:
        params = {
            "list-type": "2",
            "prefix": "data/spot/daily/klines/",
            "delimiter": "/",
            "max-keys": "1000",
        }
        if token:
            params["continuation-token"] = token
        request = urllib.request.Request(
            S3_ENDPOINT + "/?" + urllib.parse.urlencode(params),
            headers={"User-Agent": "StormGenesis-Lesson10-HistoricalBreadth/1.0"},
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            root = ElementTree.fromstring(response.read())
        pages += 1
        prefixes.extend(
            node.text for node in root.findall(
                "s3:CommonPrefixes/s3:Prefix", S3_NS
            ) if node.text
        )
        if root.findtext("s3:IsTruncated", namespaces=S3_NS) != "true":
            break
        token = root.findtext("s3:NextContinuationToken", namespaces=S3_NS)
        assert token, "S3 index marked truncated but omitted continuation token"
    assert prefixes and len(prefixes) == len(set(prefixes))
    return prefixes, pages


def _get_object(url: str):
    request = urllib.request.Request(
        url, headers={"User-Agent": "StormGenesis-Lesson10-HistoricalBreadth/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            return response.read(), response.headers
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, None
        raise


def _verify_checksum(url: str, data: bytes):
    body, _ = _get_object(url + ".CHECKSUM")
    assert body is not None, f"missing archive checksum: {url}.CHECKSUM"
    expected = body.decode("utf-8").strip().split()[0].lower()
    actual = hashlib.sha256(data).hexdigest()
    assert actual == expected, (url, expected, actual)
    return actual


def _last_modified_ms(headers):
    value = headers.get("Last-Modified")
    assert value, "archive object has no Last-Modified provenance"
    parsed = parsedate_to_datetime(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def _daily_close(data: bytes, *, symbol: str, day: str):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        csv_names = [name for name in archive.namelist() if name.endswith(".csv")]
        assert len(csv_names) == 1, (symbol, day, archive.namelist())
        with archive.open(csv_names[0]) as raw:
            rows = list(csv.reader(io.TextIOWrapper(raw, encoding="utf-8")))
    assert len(rows) == 1, (symbol, day, len(rows))
    fields = rows[0]
    assert len(fields) >= 7, (symbol, day, fields)
    close = float(fields[4])
    close_time_raw = int(fields[6])
    # Binance Spot kline timestamps are microseconds from 2025-01-01 onward.
    assert close_time_raw >= 1_000_000_000_000_000
    close_time_ms = close_time_raw // 1000
    assert math.isfinite(close) and close > 0
    return close, close_time_ms


def _build_symbol_observation(symbol: str):
    # Binance symbol folders can contain non-ASCII token names; URL-encode
    # the symbol path segment rather than sending raw Unicode in the request.
    encoded_symbol = urllib.parse.quote(symbol, safe="")
    current_key = (
        f"data/spot/daily/klines/{encoded_symbol}/1d/"
        f"{encoded_symbol}-1d-{SNAPSHOT_DAY}.zip"
    )
    previous_key = (
        f"data/spot/daily/klines/{encoded_symbol}/1d/"
        f"{encoded_symbol}-1d-{PREVIOUS_DAY}.zip"
    )
    current_url = ARCHIVE_BASE + current_key
    previous_url = ARCHIVE_BASE + previous_key

    current_data, current_headers = _get_object(current_url)
    if current_data is None:
        return "no_snapshot_day_archive", None
    previous_data, _ = _get_object(previous_url)
    if previous_data is None:
        return "no_previous_day_archive", None

    current_hash = _verify_checksum(current_url, current_data)
    previous_hash = _verify_checksum(previous_url, previous_data)
    current_close, current_time = _daily_close(
        current_data, symbol=symbol, day=SNAPSHOT_DAY
    )
    previous_close, previous_time = _daily_close(
        previous_data, symbol=symbol, day=PREVIOUS_DAY
    )
    assert previous_time < current_time, (symbol, previous_time, current_time)
    available_at = _last_modified_ms(current_headers)
    assert available_at >= current_time, (symbol, available_at, current_time)

    return "eligible", {
        "timestamp_ms": current_time,
        "return_window_start_ms": previous_time,
        "return_window_end_ms": current_time,
        "available_at_ms": available_at,
        "symbol": symbol,
        "return_pct": (current_close / previous_close - 1.0) * 100.0,
        "is_listed": True,
        "archive_sha256": {
            SNAPSHOT_DAY: current_hash,
            PREVIOUS_DAY: previous_hash,
        },
    }


def test_real_binance_spot_usdt_breadth_uses_full_archive_index_and_checksums():
    prefixes, index_pages = _list_all_spot_symbol_prefixes()
    symbols = sorted({
        prefix.rstrip("/").rsplit("/", 1)[-1]
        for prefix in prefixes
        if prefix.rstrip("/").rsplit("/", 1)[-1].endswith("USDT")
    })
    assert "BTCUSDT" in symbols
    assert len(symbols) > 100

    observations = []
    counts = {
        "no_snapshot_day_archive": 0,
        "no_previous_day_archive": 0,
        "eligible": 0,
    }
    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = {pool.submit(_build_symbol_observation, symbol): symbol
                   for symbol in symbols}
        for future in as_completed(futures):
            status, row = future.result()
            counts[status] += 1
            if row is not None:
                observations.append(row)

    assert observations
    timestamps = {row["timestamp_ms"] for row in observations}
    window_starts = {row["return_window_start_ms"] for row in observations}
    assert len(timestamps) == 1, sorted(timestamps)[:5]
    assert len(window_starts) == 1, sorted(window_starts)[:5]
    snapshot_timestamp = next(iter(timestamps))
    window_start_timestamp = next(iter(window_starts))
    available_at = max(row["available_at_ms"] for row in observations)
    observed_at = available_at + 1
    assert snapshot_timestamp - window_start_timestamp == 86_400_000

    # archive_sha256 is evidence for this test report, not an input feature.
    assets = [
        {key: value for key, value in row.items() if key != "archive_sha256"}
        for row in observations
    ]
    sidecar = run_context({
        "observed_at_ms": observed_at,
        "assets": assets,
        "breadth_btc_symbol": "BTCUSDT",
        "breadth_max_age_ms": 3 * 24 * 60 * 60 * 1000,
        "universe_metadata": {
            "is_complete": True,
            "expected_member_count": len(assets),
            "snapshot_timestamp_ms": snapshot_timestamp,
            "available_at_ms": available_at,
            "universe_id": (
                "binance_spot_usdt_pairs_with_consecutive_daily_klines_"
                + SNAPSHOT_DAY
            ),
            "source": "binance_vision_full_historical_s3_archive_index",
        },
    })
    result = sidecar["lessons"]["10"]

    report = {
        "source": "Binance Vision static historical daily kline archives",
        "snapshot_day_utc": SNAPSHOT_DAY,
        "previous_day_utc": PREVIOUS_DAY,
        "archive_symbol_prefixes": len(prefixes),
        "s3_index_pages": index_pages,
        "usdt_symbol_prefixes": len(symbols),
        "universe_definition": (
            "All Binance Spot symbols ending in USDT with checksum-verified "
            "1d archives for both snapshot day and previous UTC day."
        ),
        "eligibility_counts": counts,
        "eligible_asset_count": len(assets),
        "snapshot_timestamp_ms": snapshot_timestamp,
        "latest_archive_available_at_ms": available_at,
        "advancers": result.get("advancers"),
        "decliners": result.get("decliners"),
        "unchanged": result.get("unchanged"),
        "advance_decline_ratio": result.get("advance_decline_ratio"),
        "median_return_pct": result.get("median_return_pct"),
        "btc_return_pct": result.get("btc_return_pct"),
        "relative_breadth_vs_btc_pct": result.get("relative_breadth_vs_btc_pct"),
        "btc_dominance_pct": result.get("btc_dominance_pct"),
        "status": result.get("status"),
        "universe_complete": result.get("universe_complete"),
        "rejected": result.get("rejected"),
        "score": result.get("score"),
    }
    print("REAL_BINANCE_SPOT_USDT_BREADTH", report, flush=True)

    assert result["status"] == "available", report
    assert result["universe_complete"] is True
    assert result["asset_count"] == len(assets)
    assert result["advancers"] + result["decliners"] + result["unchanged"] == len(assets)
    assert result["btc_return_pct"] is not None
    assert result["btc_dominance_pct"] is None  # Klines do not supply market cap.
    assert result["score"] is None

    # Reuse the same full, paginated historical archive-index scan and
    # checksum-verified daily bars for Lesson 28. The member list is derived
    # from every eligible symbol, not today's current top-N market cap list.
    lesson28_rows = [
        {
            "instrument_id": row["symbol"],
            "source_id": "binance_vision_historical_daily_klines",
            "snapshot_time_ms": row["timestamp_ms"],
            "available_at_ms": row["available_at_ms"],
            "return_pct": row["return_pct"],
            "evidence_id": (
                f"binance-daily-return:{row['symbol']}:"
                f"{row['archive_sha256'][SNAPSHOT_DAY]}:"
                f"{row['archive_sha256'][PREVIOUS_DAY]}"
            ),
            "return_window_start_ms": row["return_window_start_ms"],
            "return_window_end_ms": row["return_window_end_ms"],
        }
        for row in observations
    ]
    lesson28_policy = {
        "min_assets": 3,
        "max_age_ms": 3 * 24 * 60 * 60 * 1000,
        "relative_strength_threshold_pct": 1.0,
        "snapshot_time_ms": snapshot_timestamp,
        "candidate_instrument_id": "BTCUSDT",
        "return_window_start_ms": window_start_timestamp,
        "return_window_end_ms": snapshot_timestamp,
        "return_window_ms": 86_400_000,
        "universe_manifest": {
            "universe_id": f"binance_spot_usdt_historical_cohort_{SNAPSHOT_DAY}",
            "source_id": "binance_vision_full_historical_s3_archive_index",
            "evidence_id": f"binance-universe-manifest:{SNAPSHOT_DAY}",
            "snapshot_time_ms": snapshot_timestamp,
            "available_at_ms": available_at,
            "member_instrument_ids": sorted(row["symbol"] for row in observations),
            "member_count": len(observations),
            "membership_rule": (
                "Every Binance Spot symbol ending in USDT found in the complete "
                "historical S3 archive index and having checksum-verified 1d "
                "archives on both the snapshot day and previous UTC day."
            ),
            "completeness_attested": True,
            "attestation_type": (
                "full_s3_archive_index_scan_and_checksum_verified_daily_bars"
            ),
        },
    }
    lesson28 = analyze_cross_sectional_strength(
        lesson28_rows, observed_at_ms=observed_at, policy=lesson28_policy
    )
    report["lesson28"] = {
        "status": lesson28.get("status"),
        "stance": lesson28.get("stance"),
        "candidate_return_pct": lesson28.get("candidate_return_pct"),
        "peer_median_return_pct": lesson28.get("peer_median_return_pct"),
        "relative_strength_pct": lesson28.get("relative_strength_pct"),
        "peer_count": lesson28.get("peer_count"),
        "universe_member_count": lesson28.get("universe_member_count"),
        "candidate_rank_within_cohort": lesson28.get("candidate_rank_within_cohort"),
        "manifest_membership_sha256": lesson28.get("manifest_membership_sha256"),
        "survivorship_control_status": lesson28.get("survivorship_control_status"),
    }
    print("REAL_BINANCE_LESSON28_CROSS_SECTIONAL", report["lesson28"], flush=True)
    assert lesson28["status"] == "available", (lesson28, counts)
    assert lesson28["return_window_verified"] is True
    assert lesson28["survivorship_bias_controlled"] is True
    assert lesson28["manifest_membership_consistent"] is True
    assert lesson28["universe_member_count"] == len(observations)
    assert lesson28["observed_member_count"] == len(observations)
    assert lesson28["cohort_coverage_ratio"] == 1.0
    assert lesson28["candidate_instrument_id"] == "BTCUSDT"
    assert lesson28["candidate_return_pct"] is not None
    assert lesson28["peer_median_return_pct"] is not None
    assert lesson28["independent_source_authentication"] is False

    assert sidecar["status"] == "shadow_only"
    assert sidecar["read_only"] is True
    assert sidecar["radar_mutation"] is False
    assert sidecar["real_orders_enabled"] is False
    assert sidecar["score_1_to_10"] is None
    assert sidecar["verdict"] == "NOT_EVALUATED"
