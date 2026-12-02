import csv
import gzip

import pytest

from backend.learning.tardis_book_snapshot_replay import (
    DEPTH_METRIC_ID, parse_book_snapshot_rows, read_tardis_book_snapshot_csv,
    extract_lesson38_observations, main,
)
from backend.learning.storm_genesis_lessons_36_40 import analyze_liquidity_resilience


def make_row(ts, depth=1000.0, local_lag_us=1000, symbol="BTCUSDT"):
    row = {"exchange": "binance-futures", "symbol": symbol,
           "timestamp": str(ts * 1000), "local_timestamp": str(ts * 1000 + local_lag_us)}
    row["asks[0].price"], row["asks[0].amount"] = "100.2", str(depth / 100.2)
    row["bids[0].price"], row["bids[0].amount"] = "99.8", str(depth / 99.8)
    for i in range(1, 25):
        for side in ("asks", "bids"):
            row[f"{side}[{i}].price"] = ""
            row[f"{side}[{i}].amount"] = ""
    return row


def test_parser_microseconds_depth_and_deterministic_evidence():
    rows = [make_row(1_700_000_000_000), make_row(1_700_000_000_100)]
    first, second = parse_book_snapshot_rows(rows), parse_book_snapshot_rows(rows)
    assert first[0].exchange_time_ms == 1_700_000_000_000
    assert first[0].depth_quote_notional == pytest.approx(1000)
    assert first[0].evidence_id == second[0].evidence_id


def test_parser_rejects_crossed_locked_and_partial_books():
    crossed = make_row(1_700_000_000_000)
    crossed["bids[0].price"] = "101"
    with pytest.raises(ValueError, match="crossed_or_locked_book"):
        parse_book_snapshot_rows([crossed])
    partial = make_row(1_700_000_000_000)
    partial["asks[1].price"] = "100.3"
    with pytest.raises(ValueError, match="partial_book_level"):
        parse_book_snapshot_rows([partial])


def test_parser_rejects_timestamp_order_lag_and_wrong_symbol():
    future_local = make_row(1_700_000_000_000, local_lag_us=-1000)
    submillisecond_future = make_row(1_700_000_000_000, local_lag_us=-1)
    with pytest.raises(ValueError, match="timestamp_order"):
        parse_book_snapshot_rows([future_local])
    with pytest.raises(ValueError, match="timestamp_order"):
        parse_book_snapshot_rows([submillisecond_future])
    with pytest.raises(ValueError, match="unexpected_symbol"):
        parse_book_snapshot_rows([make_row(1_700_000_000_000)], expected_symbol="ETHUSDT")


def test_parser_rejects_duplicate_price_levels():
    duplicate = make_row(1_700_000_000_000)
    duplicate["asks[1].price"], duplicate["asks[1].amount"] = "100.2", "1"
    with pytest.raises(ValueError, match="duplicate_book_level_price"):
        parse_book_snapshot_rows([duplicate])


def test_gzip_archive_reader_is_offline_and_functional(tmp_path):
    record = make_row(1_700_000_000_000)
    archive = tmp_path / "sample.csv.gz"
    with gzip.open(archive, "wt", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(record))
        writer.writeheader()
        writer.writerow(record)
    assert len(read_tardis_book_snapshot_csv(archive)) == 1


def test_replay_extracts_only_fixed_horizon_against_trailing_baseline():
    base = 1_700_000_000_000
    snapshots = parse_book_snapshot_rows(
        [make_row(base + i * 1000) for i in range(12)]
        + [make_row(base + 12_000, depth=500), make_row(base + 17_000, depth=700)]
    )
    result = extract_lesson38_observations(
        snapshots, instrument_id="BTCUSDT", observed_at_ms=base + 20_000,
        baseline_window=10, min_baseline_snapshots=10, shock_drop_pct=35,
        target_post_shock_delay_ms=5000, post_shock_delay_tolerance_ms=0,
        refractory_ms=30000, max_pre_shock_gap_ms=2000)
    assert len(result) == 1
    assert result[0]["depth_metric_id"] == DEPTH_METRIC_ID
    assert result[0]["shock_time_ms"] == base + 12_000
    assert result[0]["post_shock_snapshot_time_ms"] == base + 17_000
    assert result[0]["pre_shock_depth"] > result[0]["post_shock_depth"]
    assert result[0]["baseline_snapshot_count"] == 10
    assert len(result[0]["baseline_evidence_ids"]) == 10
    assert result[0]["baseline_window_start_ms"] == base + 2_000
    assert result[0]["baseline_window_end_ms"] == base + 11_000
    assert result[0]["evidence_id"].startswith("tardis-book25-event:")


def test_replay_excludes_post_snapshot_not_available_at_asof_cutoff():
    base = 1_700_000_000_000
    snapshots = parse_book_snapshot_rows(
        [make_row(base + i * 1000) for i in range(12)]
        + [make_row(base + 12_000, depth=500),
           make_row(base + 17_000, depth=700, local_lag_us=5_000_000)])
    result = extract_lesson38_observations(
        snapshots, instrument_id="BTCUSDT", observed_at_ms=base + 18_000,
        baseline_window=10, min_baseline_snapshots=10, shock_drop_pct=35,
        target_post_shock_delay_ms=5000, post_shock_delay_tolerance_ms=0,
        refractory_ms=30000, max_pre_shock_gap_ms=2000)
    assert result == []


def test_replay_preserves_capture_order_when_exchange_timestamps_regress():
    base = 1_700_000_000_000
    rows = [make_row(base + i * 1000) for i in range(12)]
    # A late exchange-clock correction/regression must not invalidate the file
    # or cause sorting; later capture row still remains later in causal order.
    rows += [make_row(base + 11_500, depth=500),
             make_row(base + 16_500, depth=700)]
    snapshots = parse_book_snapshot_rows(rows)
    result = extract_lesson38_observations(
        snapshots, instrument_id="BTCUSDT", observed_at_ms=base + 20_000,
        baseline_window=10, min_baseline_snapshots=10, shock_drop_pct=35,
        target_post_shock_delay_ms=5000, post_shock_delay_tolerance_ms=0,
        refractory_ms=30000, max_pre_shock_gap_ms=2000)
    assert len(result) == 1
    assert result[0]["pre_shock_snapshot_time_ms"] < result[0]["shock_time_ms"]
    assert result[0]["shock_time_ms"] < result[0]["post_shock_snapshot_time_ms"]
    assert result[0]["shock_time_ms"] == base + 11_500
    assert result[0]["baseline_window_start_ms"] == base + 2_000
    assert result[0]["baseline_window_end_ms"] == base + 11_000

def test_replay_rejects_invalid_capture_row_order():
    snapshots = parse_book_snapshot_rows([
        make_row(1_700_000_000_000), make_row(1_700_000_000_100)])
    from dataclasses import replace
    corrupted = [snapshots[0], replace(snapshots[1], row_index=snapshots[0].row_index)]
    with pytest.raises(ValueError, match="snapshot_capture_order_not_monotonic"):
        extract_lesson38_observations(
            corrupted, instrument_id="BTCUSDT", observed_at_ms=2_000_000_000_000)


def test_replay_validates_policy_and_never_assigns_score():
    with pytest.raises(ValueError, match="invalid_baseline_window"):
        extract_lesson38_observations([], instrument_id="BTCUSDT", observed_at_ms=1,
                                      baseline_window=2, min_baseline_snapshots=3)


def test_replay_observation_is_accepted_by_lesson38_as_risk_only_context():
    base = 1_700_000_000_000
    snapshots = parse_book_snapshot_rows(
        [make_row(base + i * 1000) for i in range(12)]
        + [make_row(base + 12_000, depth=500), make_row(base + 17_000, depth=700)]
    )
    observations = extract_lesson38_observations(
        snapshots, instrument_id="BTCUSDT", observed_at_ms=base + 20_000,
        baseline_window=10, min_baseline_snapshots=10, shock_drop_pct=35,
        target_post_shock_delay_ms=5000, post_shock_delay_tolerance_ms=0,
        refractory_ms=30000, max_pre_shock_gap_ms=2000)
    result = analyze_liquidity_resilience(
        observations, observed_at_ms=base + 20_000,
        policy={"instrument_id": "BTCUSDT", "depth_metric_id": DEPTH_METRIC_ID,
                "available_at_ms": base + 18_000, "max_age_ms": 100_000,
                "min_shocks": 1, "min_recovery_ratio": 0.8,
                "target_post_shock_delay_ms": 5000,
                "post_shock_delay_tolerance_ms": 0, "max_pre_shock_gap_ms": 2000})
    assert result["status"] == "available"
    assert result["shock_count"] == 1
    assert result["stance"] == "neutral"
    assert result["risk_context_only"] is True
    assert result["directional_vote"] is False
    assert result["score"] is None


def test_parser_rejects_mixed_symbols_or_exchanges_in_one_archive():
    with pytest.raises(ValueError, match="mixed_exchange_or_symbol_in_archive"):
        parse_book_snapshot_rows([
            make_row(1_700_000_000_000),
            make_row(1_700_000_000_100, symbol="ETHUSDT")])


def test_replay_does_not_use_late_arriving_pre_shock_snapshots_in_baseline():
    base = 1_700_000_000_000
    rows = [make_row(base + i * 1000, local_lag_us=5_000_000 if i in (8, 9) else 1000)
            for i in range(10)]
    rows += [make_row(base + 10_000, depth=500), make_row(base + 15_000, depth=700)]
    snapshots = parse_book_snapshot_rows(rows)
    result = extract_lesson38_observations(
        snapshots, instrument_id="BTCUSDT", observed_at_ms=base + 20_000,
        baseline_window=10, min_baseline_snapshots=10, shock_drop_pct=35,
        target_post_shock_delay_ms=5000, post_shock_delay_tolerance_ms=0,
        refractory_ms=30000, max_pre_shock_gap_ms=2000)
    assert result == []



def test_parser_rejects_unsorted_ask_and_bid_levels_instead_of_repairing_them():
    unsorted_ask = make_row(1_700_000_000_000)
    unsorted_ask["asks[1].price"], unsorted_ask["asks[1].amount"] = "100.4", "1"
    unsorted_ask["asks[2].price"], unsorted_ask["asks[2].amount"] = "100.3", "1"
    with pytest.raises(ValueError, match="ask_levels_not_strictly_ascending"):
        parse_book_snapshot_rows([unsorted_ask])

    unsorted_bid = make_row(1_700_000_000_000)
    unsorted_bid["bids[1].price"], unsorted_bid["bids[1].amount"] = "99.6", "1"
    unsorted_bid["bids[2].price"], unsorted_bid["bids[2].amount"] = "99.7", "1"
    with pytest.raises(ValueError, match="bid_levels_not_strictly_descending"):
        parse_book_snapshot_rows([unsorted_bid])


def test_parser_rejects_empty_archive():
    with pytest.raises(ValueError, match="empty_tardis_archive"):
        parse_book_snapshot_rows([])



def test_cli_runs_lesson38_evaluator_and_keeps_genesis_shadow_only(tmp_path, capsys):
    base = 1_700_000_000_000
    rows = ([make_row(base + i * 1000) for i in range(12)]
            + [make_row(base + 12_000, depth=500),
               make_row(base + 17_000, depth=700)])
    archive = tmp_path / "BTCUSDT.csv"
    with archive.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    rc = main([
        str(archive), "--exchange", "binance-futures", "--symbol", "BTCUSDT",
        "--instrument-id", "BTCUSDT", "--observed-at-ms", str(base + 20_000),
        "--baseline-window", "10", "--min-baseline-snapshots", "10",
        "--shock-drop-pct", "35", "--target-post-shock-delay-ms", "5000",
        "--post-shock-delay-tolerance-ms", "0", "--refractory-ms", "30000",
        "--max-pre-shock-gap-ms", "2000",
    ])
    import json
    report = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert report["lesson38_result"]["status"] == "partial"
    assert report["lesson38_result"]["shock_count"] == 1
    assert report["lesson38_result"]["stance"] == "unknown"
    assert report["genesis_score"] is None
    assert report["verdict"] == "UNKNOWN"
    assert report["mode_guard"] == "SHADOW_ONLY"
    assert len(report["archive_sha256"]) == 64


# Regression note: partial Lesson 38 outputs use the canonical stance "unknown".
