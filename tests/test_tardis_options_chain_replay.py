from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
from pathlib import Path

import pytest

from backend.learning.tardis_options_chain_replay import (
    evaluate_lesson37_archives,
    parse_tardis_options_chain_rows,
    read_tardis_options_chain_snapshot,
)

NOW = 1_800_000_000_000


def _row(*, symbol="BTC-2027-01-29-100000-C", option_type="call",
         local_ms=NOW-1_000, timestamp_ms=NOW-1_100, delta=0.25,
         mark_iv=62.5, underlying="SYN.BTC-2027-01-29", expiry_ms=NOW+86_400_000,
         exchange="deribit", strike=100_000):
    return {
        "exchange": exchange,
        "symbol": symbol,
        "timestamp": str(timestamp_ms * 1000),
        "local_timestamp": str(local_ms * 1000),
        "type": option_type,
        "strike_price": str(strike),
        "expiration": str(expiry_ms * 1000),
        "mark_iv": str(mark_iv),
        "underlying_index": underlying,
        "delta": str(delta),
    }


def test_tardis_options_parser_uses_capture_time_and_latest_contract_state():
    older = _row(local_ms=NOW-2_000, timestamp_ms=NOW-2_100, mark_iv=55.0)
    latest = _row(local_ms=NOW-1_000, timestamp_ms=NOW-1_100, mark_iv=62.5)
    put = _row(
        symbol="BTC-2027-01-29-100000-P", option_type="put",
        local_ms=NOW-1_500, timestamp_ms=NOW-1_600, delta=-0.25, mark_iv=68.0,
    )
    eth = _row(
        symbol="ETH-2027-01-29-3000-C", underlying="SYN.ETH-2027-01-29",
        local_ms=NOW-900, timestamp_ms=NOW-1_000,
    )
    future = _row(
        symbol="BTC-2027-01-29-110000-C", local_ms=NOW+1_000,
        timestamp_ms=NOW+900,
    )
    parsed = parse_tardis_options_chain_rows(
        [older, put, latest, eth, future],
        expected_exchange="deribit", instrument_id="BTC",
        observed_at_ms=NOW, max_snapshot_age_ms=10_000,
    )
    observations = parsed["observations"]
    assert parsed["status"] == "available"
    assert len(observations) == 2
    by_type = {row["option_type"]: row for row in observations}
    assert by_type["call"]["implied_vol_pct"] == 62.5
    assert by_type["call"]["snapshot_time_ms"] == NOW-1_000
    assert by_type["call"]["available_at_ms"] == NOW-1_000
    assert by_type["put"]["delta"] == -0.25
    assert all(row["implied_vol_unit"] == "percent" for row in observations)
    assert all(row["implied_vol_input_unit"] == "percent" for row in observations)
    assert all(row["evidence_id"].startswith("tardis-options-chain:") for row in observations)
    assert parsed["stats"]["records_after_cutoff"] == 1
    assert parsed["stats"]["selected_contracts"] == 2


def test_tardis_options_parser_normalizes_okx_fraction_to_percent_without_heuristics():
    call = _row(
        exchange="okex-options", symbol="BTC-2027-01-29-100000-C",
        mark_iv=0.6055,
    )
    put = _row(
        exchange="okex-options", symbol="BTC-2027-01-29-100000-P",
        option_type="put", delta=-0.25, mark_iv=0.5967,
        local_ms=NOW-900, timestamp_ms=NOW-1_000,
    )
    parsed = parse_tardis_options_chain_rows(
        [call, put], expected_exchange="okex-options", instrument_id="BTC",
        observed_at_ms=NOW, max_snapshot_age_ms=10_000,
    )
    by_type = {row["option_type"]: row for row in parsed["observations"]}
    assert by_type["call"]["raw_mark_iv"] == 0.6055
    assert by_type["call"]["implied_vol_input_unit"] == "fraction"
    assert by_type["call"]["implied_vol_pct"] == pytest.approx(60.55)
    assert by_type["put"]["implied_vol_pct"] == pytest.approx(59.67)
    assert all(row["implied_vol_unit"] == "percent" for row in parsed["observations"])


def test_tardis_options_parser_drops_stale_expired_and_missing_iv_rows():
    stale = _row(local_ms=NOW-60_000, timestamp_ms=NOW-60_100)
    expired = _row(
        symbol="BTC-EXPIRED-C", local_ms=NOW-1_000, timestamp_ms=NOW-1_100,
        expiry_ms=NOW-1,
    )
    missing_iv = _row(
        symbol="BTC-NO-IV-C", local_ms=NOW-500, timestamp_ms=NOW-600,
        mark_iv="",
    )
    parsed = parse_tardis_options_chain_rows(
        [stale, expired, missing_iv],
        expected_exchange="deribit", instrument_id="BTC",
        observed_at_ms=NOW, max_snapshot_age_ms=5_000,
    )
    assert parsed["status"] == "partial"
    assert parsed["observations"] == []
    assert parsed["stats"]["records_stale"] == 1
    assert parsed["stats"]["records_expired"] == 1
    assert parsed["stats"]["records_missing_delta_or_mark_iv"] == 1


def test_tardis_options_parser_rejects_capture_time_regression_and_exchange_mix():
    first = _row(local_ms=NOW-1_000, timestamp_ms=NOW-1_100)
    regressed = _row(
        symbol="BTC-OTHER-C", local_ms=NOW-2_000, timestamp_ms=NOW-2_100,
    )
    with pytest.raises(ValueError, match="options_capture_order_not_monotonic"):
        parse_tardis_options_chain_rows(
            [first, regressed], expected_exchange="deribit",
            instrument_id="BTC", observed_at_ms=NOW,
        )

    other_exchange = _row(
        symbol="BTC-OTHER-C", exchange="okex-options",
        local_ms=NOW-900, timestamp_ms=NOW-1_000,
    )
    with pytest.raises(ValueError, match="mixed_exchange_in_options_archive"):
        parse_tardis_options_chain_rows(
            [first, other_exchange], expected_exchange="deribit",
            instrument_id="BTC", observed_at_ms=NOW,
        )


def test_tardis_options_csv_gzip_reader_checks_required_schema(tmp_path):
    archive = tmp_path / "options.csv.gz"
    fields = list(_row().keys())
    with gzip.open(archive, "wt", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerow(_row())
    parsed = read_tardis_options_chain_snapshot(
        archive, expected_exchange="deribit", instrument_id="BTC",
        observed_at_ms=NOW, max_snapshot_age_ms=5_000,
    )
    assert parsed["stats"]["selected_contracts"] == 1

    wrong = tmp_path / "wrong.csv"
    wrong.write_text("exchange,symbol\nderibit,BTC-C\n", encoding="utf-8")
    with pytest.raises(ValueError, match="options_chain_missing_columns"):
        read_tardis_options_chain_snapshot(
            wrong, expected_exchange="deribit", instrument_id="BTC",
            observed_at_ms=NOW,
        )


def test_lesson37_replays_real_deribit_and_okx_options_chain_archives():
    paths = {
        "deribit": os.environ.get("STORM_GENESIS_TARDIS_DERIBIT_OPTIONS_ARCHIVE"),
        "okex-options": os.environ.get("STORM_GENESIS_TARDIS_OKX_OPTIONS_ARCHIVE"),
    }
    observed_at = os.environ.get("STORM_GENESIS_TARDIS_OPTIONS_OBSERVED_AT_MS")
    if not all(paths.values()) or not observed_at:
        pytest.skip("real Tardis option archives are supplied only by the dedicated CI workflow")
    observed_at_ms = int(observed_at)
    specs = tuple((path, exchange) for exchange, path in paths.items())
    report = evaluate_lesson37_archives(
        specs, instrument_id="BTC", observed_at_ms=observed_at_ms,
        max_snapshot_age_ms=86_400_000, max_snapshot_skew_ms=3_600_000,
        min_sources=2, min_tenors=2,
    )
    for item, (path, exchange) in zip(report["archive_reports"], specs):
        digest = hashlib.sha256()
        with Path(path).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        item["sha256"] = digest.hexdigest()
        item["compressed_bytes"] = Path(path).stat().st_size

    result = report["lesson37_result"]
    print("REAL_LESSON37_TARDIS_OPTIONS_REPLAY", json.dumps(report, sort_keys=True), flush=True)
    assert report["observation_count"] > 0
    assert result["status"] == "available", report
    assert result["instrument_id"] == "BTC"
    assert result["tenor_count"] >= 2
    # The real 2020-03-01 archives use different native IV scales. A unit
    # normalization regression would produce a near-100x cross-venue mismatch.
    for tenor in result["tenors"]:
        ivs = [pair["call_iv_pct"] for pair in tenor["source_pairs"]]
        ivs += [pair["put_iv_pct"] for pair in tenor["source_pairs"]]
        assert all(10.0 <= iv <= 300.0 for iv in ivs), tenor
    assert set(result["source_ids"]) == {"deribit", "okex-options"}
    assert all(tenor["source_pair_count"] == 2 for tenor in result["tenors"])
    assert all(
        {pair["source_id"] for pair in tenor["source_pairs"]} == {"deribit", "okex-options"}
        for tenor in result["tenors"]
    )
    assert result["evidence_ids"]
    assert len(result["evidence_ids"]) == len(set(result["evidence_ids"]))
    assert result["derived_evidence_id_count"] == 0
    assert result["source_independence"] == "not_verified"
    assert result["risk_context_only"] is True
    assert result["directional_vote"] is False
    assert result["no_directional_price_forecast"] is True
    assert result["score"] is None
    assert result["stance"] == "neutral"
    assert report["genesis_score"] is None
    assert report["verdict"] == "UNKNOWN"
    assert report["mode_guard"] == "SHADOW_ONLY"
    assert report["runner_result"] == result
    assert report["runner_status"] == "shadow_only"
    assert report["runner_vote_ready"] is False
    assert report["affects_radar_membership"] is False
    assert report["affects_radar_order"] is False
    assert report["affects_radar_rank"] is False
    assert report["real_orders_enabled"] is False
