from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from urllib.parse import parse_qs, urlparse

import pytest

from backend.learning.storm_genesis_historical_sources import (
    HistoricalSourceError,
    HistoricalWindow,
    download_binance_vision_monthly_klines,
    download_cryptohftdata_hour,
    fetch_bybit_funding_history,
    fetch_bybit_historical_klines,
    fetch_bybit_open_interest_history,
    fetch_fred_alfred_vintage,
    fetch_okx_historical_candles,
    build_genesis_historical_payload,
    fetch_historical_ohlcv_with_fallback,
    fetch_historical_multi_timeframe_structure,
    fetch_historical_cross_venue_orderbooks,
    fetch_coinmetrics_community_onchain_metrics,
    fetch_blockchain_com_charts_onchain_metrics,
    build_lesson23_historical_payload,
)
from backend.learning.storm_genesis_research import run_lessons_21_to_24


def _json_bytes(value):
    return json.dumps(value).encode("utf-8")


def _archive(rows):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
        text = io.StringIO()
        writer = csv.writer(text)
        for row in rows:
            writer.writerow(row)
        zf.writestr("ETHUSDT-1d-2024-03.csv", text.getvalue())
    return output.getvalue()


def test_historical_window_rejects_open_ended_and_future_ranges():
    with pytest.raises(ValueError):
        HistoricalWindow(100, 200, 199)
    with pytest.raises(ValueError):
        HistoricalWindow(0, 200, 200)
    assert HistoricalWindow(100, 200, 200).contains(199)
    assert not HistoricalWindow(100, 200, 200).contains(200)


def test_binance_archive_sha_and_spot_microseconds_are_verified():
    # Spot archive timestamps after 2025 are microseconds; this fixed test row
    # uses 2025-01-01 UTC in microseconds.
    open_us = 1_735_689_600_000_000
    close_us = open_us + 86_399_999_000
    raw = _archive([[open_us, "3000", "3100", "2900", "3050", "10", close_us,
                     "30000", "100", "5", "15000", "0"]])
    digest = hashlib.sha256(raw).hexdigest().encode("ascii") + b"  ETHUSDT-1d-2025-01.zip\n"
    responses = [raw, digest]
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        return responses.pop(0)

    result = download_binance_vision_monthly_klines(
        "ETHUSDT", "1d", "2025-01", market="spot", transport=transport,
    )
    assert result["archive_sha256"] == hashlib.sha256(raw).hexdigest()
    assert result["rows"][0]["open_time_ms"] == open_us // 1000
    assert result["rows"][0]["close_time_ms"] == close_us // 1000
    assert len(calls) == 2 and calls[1].endswith(".CHECKSUM")


def test_binance_fallback_excludes_candle_not_closed_at_historical_asof():
    # Three consecutive 1m rows; the final one has started but is still open
    # at observed_at_ms. Binance close_time_ms is inclusive.
    base = 1_700_000_000_000
    rows = [
        [base, "10", "11", "9", "10.5", "2", base + 59_999,
         "21", "10", "1", "10.5", "0"],
        [base + 60_000, "10.5", "11", "10", "10.8", "3", base + 119_999,
         "32", "15", "2", "16", "0"],
        [base + 120_000, "10.8", "12", "10.5", "11.5", "4", base + 179_999,
         "45", "20", "2", "23", "0"],
    ]
    raw = _archive(rows)
    checksum = hashlib.sha256(raw).hexdigest().encode("ascii") + b" archive.zip\n"
    responses = [raw, checksum]

    def transport(url, headers, timeout):
        return responses.pop(0)

    # As-of occurs halfway through the third bar. Only the two completed bars
    # may be returned from the Binance source.
    observed = base + 150_000
    window = HistoricalWindow(base, observed, observed)
    result = fetch_historical_ohlcv_with_fallback(
        "ETHUSDT", 60_000, window,
        source_order=("binance_vision",),
        binance_interval="1m", binance_market="spot",
        transport=transport,
    )

    assert result["provider"] == "binance_vision"
    assert len(result["rows"]) == 2
    assert [row["open_time_ms"] for row in result["rows"]] == [base, base + 60_000]
    assert all(row["close_time_ms"] + 1 <= observed for row in result["rows"])
    assert result["completeness"] == "gap_free_in_supplied_rows"


def test_binance_archive_rejects_checksum_mismatch():
    raw = _archive([[1_709_251_200_000, "3000", "3100", "2900", "3050", "10",
                     1_709_337_599_999, "30000", "100", "5", "15000", "0"]])
    responses = [raw, b"0" * 64]

    def transport(url, headers, timeout):
        return responses.pop(0)

    with pytest.raises(HistoricalSourceError, match="SHA-256 mismatch"):
        download_binance_vision_monthly_klines("ETHUSDT", "1d", "2024-03", transport=transport)


def test_bybit_klines_are_sorted_and_only_closed_bars_are_kept():
    window = HistoricalWindow(1_700_000_000_000, 1_700_000_300_000, 1_700_000_300_000)
    # API returns newest first. One unclosed candle must be rejected by as-of.
    response = {
        "retCode": 0,
        "result": {"category": "linear", "symbol": "ETHUSDT", "list": [
            ["1700002800000", "10", "12", "9", "11", "100", "1100"],
            ["1700000180000", "10", "11", "9", "10", "90", "900"],
        ]},
    }
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        return _json_bytes(response)

    out = fetch_bybit_historical_klines("ETHUSDT", "1", window, transport=transport)
    assert out["source_id"] == "bybit:linear:ETHUSDT:1"
    assert [x["open_time_ms"] for x in out["rows"]] == [1_700_000_180_000]
    q = parse_qs(urlparse(calls[0]).query)
    assert q["start"] == [str(window.start_ms)]
    assert q["end"] == [str(window.end_ms)]
    assert q["limit"] == ["1000"]


def test_bybit_klines_retry_official_alternate_host_after_primary_403():
    window = HistoricalWindow(1_700_000_000_000, 1_700_000_300_000, 1_700_000_300_000)
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        if url.startswith("https://api.bybit.com/"):
            raise HistoricalSourceError("historical request failed: HTTPError: HTTP Error 403: Forbidden")
        assert url.startswith("https://api.bytick.com/")
        return _json_bytes({"retCode": 0, "result": {
            "category": "spot", "symbol": "ETHUSDT", "list": [
                ["1700000000000", "10", "11", "9", "10.5", "2", "21"],
            ],
        }})

    result = fetch_bybit_historical_klines(
        "ETHUSDT", "1", window, category="spot", transport=transport,
    )
    assert result["provider"] == "bybit_v5_historical"
    assert len(result["rows"]) == 1
    assert len(calls) == 2
    assert calls[0].startswith("https://api.bybit.com/")
    assert calls[1].startswith("https://api.bytick.com/")
    # Both requests retain exactly the same historical bounds; no live endpoint.
    assert "start=1700000000000" in calls[0] and "end=1700000300000" in calls[0]
    assert "start=1700000000000" in calls[1] and "end=1700000300000" in calls[1]


def test_bybit_klines_fail_closed_if_both_official_hosts_are_region_blocked():
    window = HistoricalWindow(1_700_000_000_000, 1_700_000_300_000, 1_700_000_300_000)
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        raise HistoricalSourceError("historical request failed: HTTPError: HTTP Error 403: Forbidden")

    with pytest.raises(HistoricalSourceError, match="403"):
        fetch_bybit_historical_klines(
            "ETHUSDT", "1", window, category="spot", transport=transport,
        )
    assert len(calls) == 2
    assert calls[0].startswith("https://api.bybit.com/")
    assert calls[1].startswith("https://api.bytick.com/")


def test_bybit_funding_always_sends_both_bounds_and_allows_negative_rate():
    window = HistoricalWindow(1_700_000_000_000, 1_700_100_000_000, 1_700_100_000_000)
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        return _json_bytes({"retCode": 0, "result": {"list": [
            {"fundingRateTimestamp": "1700050000000", "fundingRate": "-0.0001"}
        ]}})

    out = fetch_bybit_funding_history("ETHUSDT", window, transport=transport)
    q = parse_qs(urlparse(calls[0]).query)
    assert q["startTime"] == [str(window.start_ms)]
    assert q["endTime"] == [str(window.end_ms)]
    assert out["rows"][0]["rate"] == -0.0001


def test_bybit_oi_uses_cursor_and_documented_linear_base_unit():
    window = HistoricalWindow(1_700_000_000_000, 1_700_100_000_000, 1_700_100_000_000)
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        return _json_bytes({"retCode": 0, "result": {
            "symbol": "ETHUSDT", "nextPageCursor": "cursor-2" if len(calls) == 1 else "",
            "list": [{"timestamp": "1700050000000", "openInterest": "1000"}],
        }})

    out = fetch_bybit_open_interest_history("ETHUSDT", window, transport=transport)
    assert len(calls) == 2
    assert "cursor=cursor-2" in calls[1]
    assert out["rows"][0]["unit"] == "base_coin"
    assert out["rows"][0]["unit_basis"] == "linear_base_coin"


def test_okx_historical_candles_reject_unconfirmed_bar():
    window = HistoricalWindow(1_700_000_000_000, 1_700_000_300_000, 1_700_000_300_000)

    def transport(url, headers, timeout):
        return _json_bytes({"code": "0", "msg": "", "data": [
            ["1700000180000", "10", "12", "9", "11", "2", "2", "22", "1"],
            ["1700000120000", "10", "11", "9", "10", "1", "1", "10", "0"],
        ]})

    out = fetch_okx_historical_candles("ETH-USDT", "1m", window, transport=transport)
    assert len(out["rows"]) == 1
    assert out["rows"][0]["confirm"] == "1"
    assert out["rows"][0]["volume_unit"] == "field_specific_do_not_merge"


def test_cryptohftdata_uses_exact_historical_file_and_hashes_bytes():
    payload = b"PAR1historical-parquet-test"
    urls = []

    def transport(url, headers, timeout):
        urls.append(url)
        return payload

    out = download_cryptohftdata_hour(
        "binance_futures", "ETHUSDT", "liquidations", "2025-08-01", 20,
        transport=transport,
    )
    assert out["file_path"] == "binance_futures/2025-08-01/20/ETHUSDT_liquidations.parquet"
    assert out["sha256"] == hashlib.sha256(payload).hexdigest()
    assert "file=" in urls[0]
    assert "latest" not in urls[0].lower()


def test_fred_vintage_request_is_explicit_and_keeps_asof_vintage():
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        return _json_bytes({"observations": [
            {"date": "2022-12-01", "value": "4.0", "realtime_start": "2022-12-01"},
            {"date": "2022-12-02", "value": ".", "realtime_start": "2022-12-02"},
        ]})

    out = fetch_fred_alfred_vintage(
        "FEDFUNDS", "2022-12-01", "2022-12-31", "2023-01-15",
        api_key="a" * 32, transport=transport,
    )
    query = parse_qs(urlparse(calls[0]).query)
    assert query["vintage_dates"] == ["2023-01-15"]
    assert query["observation_end"] == ["2022-12-31"]
    assert query["output_type"] == ["2"]
    assert out["revision_safe"] is True
    assert len(out["rows"]) == 1


def test_fred_requires_api_key_and_no_unbounded_range():
    with pytest.raises(ValueError):
        fetch_fred_alfred_vintage("FEDFUNDS", "2022-01-01", "2022-12-31", "2023-01-01", api_key="")



def test_cross_venue_orderbook_fetch_keeps_market_and_source_identity(monkeypatch):
    calls = []

    def fake_transport(url, headers, timeout):
        calls.append(url)
        return b"PARQUET_BYTES"

    out = fetch_historical_cross_venue_orderbooks(
        "BTCUSDT", "spot", "2026-09-02", 12,
        venue_order=("binance", "bybit", "okx", "bitget"),
        venue_symbol_map={"okx": "BTC-USDT"},
        min_venues=2, transport=fake_transport,
    )
    assert out["status"] == "available"
    assert out["downloaded_venue_count"] == 4
    assert out["venue_ids"] == ["binance", "bybit", "okx", "bitget"]
    assert len(calls) == 4
    assert all("/v1/download?" in url for url in calls)
    assert all(item["dataset"] == "orderbook" for item in out["files"])
    assert {item["file_symbol"] for item in out["files"]} == {"BTCUSDT", "BTC-USDT"}
    assert {item["instrument_type"] for item in out["files"]} == {"spot"}
    assert len({item["sha256"] for item in out["files"]}) == 1
    assert all(item["timestamps_validated"] is False for item in out["files"])


def test_cross_venue_orderbook_fetch_rejects_spot_perpetual_venue_mix():
    with pytest.raises(ValueError):
        fetch_historical_cross_venue_orderbooks(
            "BTCUSDT", "spot", "2026-09-02", 12,
            venue_order=("binance", "aster"),
        )


def test_multi_timeframe_fetch_falls_back_as_one_provider_package(monkeypatch):
    from backend.learning import storm_genesis_historical_sources as sources

    window = HistoricalWindow(1_700_000_000_000, 1_700_100_000_000,
                              1_700_100_000_000)
    calls = []

    def fake_fetch(symbol, interval_ms, requested_window, **kwargs):
        provider = kwargs["source_order"][0]
        calls.append((provider, interval_ms))
        if provider == "binance_vision" and interval_ms == 3_600_000:
            raise HistoricalSourceError("hourly archive unavailable")
        close_semantics = "inclusive" if provider == "binance_vision" else "exclusive"
        rows = []
        for index in range(12):
            open_ms = requested_window.start_ms + index * interval_ms
            close_ms = open_ms + interval_ms - (1 if close_semantics == "inclusive" else 0)
            rows.append({
                "open_time_ms": open_ms, "close_time_ms": close_ms,
                "open": 100.0, "high": 101.0, "low": 99.0,
                "close": 100.5, "volume": 10.0,
            })
        return {
            "provider": provider, "source_id": f"{provider}:BTCUSDT:{interval_ms}",
            "close_time_semantics": close_semantics, "rows": rows,
            "interior_gap_count": 0, "provider_metadata": {},
        }

    monkeypatch.setattr(sources, "fetch_historical_ohlcv_with_fallback", fake_fetch)
    out = fetch_historical_multi_timeframe_structure(
        "BTCUSDT", "BTCUSDT", "USDT", ("15m", "1h"), window,
        source_order=("binance_vision", "bybit_v5_historical"),
    )
    assert out["status"] == "available"
    assert out["provider"] == "bybit_v5_historical"
    assert out["coverage"]["usable_timeframes"] == 2
    assert calls == [
        ("binance_vision", 900_000), ("binance_vision", 3_600_000),
        ("bybit_v5_historical", 900_000), ("bybit_v5_historical", 3_600_000),
    ]
    assert {frame["venue_id"] for frame in out["timeframes"]} == {"bybit"}
    assert {frame["instrument_type"] for frame in out["timeframes"]} == {"spot"}
    assert all(frame["availability_semantics"] == "bar_close_time_proxy"
               for frame in out["timeframes"])
    for frame in out["timeframes"]:
        assert all(bar["close_time_ms"] - bar["open_time_ms"] == frame["interval_ms"]
                   for bar in frame["bars"])


def test_payload_builder_preserves_missing_lesson_inputs_and_canonical_asof():
    bars = [
        {"open_time_ms": 1_700_000_000_000, "close_time_ms": 1_700_000_060_000,
         "open": 10, "high": 11, "low": 9, "close": 10.5, "volume": 1},
        {"open_time_ms": 1_700_000_060_000, "close_time_ms": 1_700_000_120_000,
         "open": 10.5, "high": 12, "low": 10, "close": 11.5, "volume": 2},
    ]
    payload = build_genesis_historical_payload(
        symbol="ETHUSDT", instrument_id="ETHUSDT", interval_ms=60_000,
        observed_at_ms=1_700_000_120_000, bars=bars,
        source_id="binance_vision:um:ETHUSDT:1m", close_time_semantics="exclusive",
        research_payload={"lesson_21_payload": {
            "timeframes": [], "policy": {"min_timeframes": 2},
        }},
    )
    assert payload["foundation_payload"]["bars"] is bars
    assert payload["context_payload"]["bars"] is bars
    assert payload["advanced_payload"]["bars"] is bars
    assert "funding" not in payload["context_payload"]
    assert "liquidation_events" not in payload["advanced_payload"]
    assert "news_payload" not in payload["extended_payload"]
    assert payload["research_payload"]["lesson_21_payload"]["policy"]["min_timeframes"] == 2


def test_payload_builder_rejects_future_or_duplicate_bars():
    rows = [
        {"open_time_ms": 1_700_000_000_000, "close_time_ms": 1_700_000_060_000},
        {"open_time_ms": 1_700_000_000_000, "close_time_ms": 1_700_000_060_000},
    ]
    with pytest.raises(ValueError, match="strictly chronological"):
        build_genesis_historical_payload(
            symbol="ETHUSDT", instrument_id="ETHUSDT", interval_ms=60_000,
            observed_at_ms=1_700_000_120_000, bars=rows, source_id="test",
            close_time_semantics="exclusive",
        )
    with pytest.raises(ValueError, match="not closed"):
        build_genesis_historical_payload(
            symbol="ETHUSDT", instrument_id="ETHUSDT", interval_ms=60_000,
            observed_at_ms=1_700_000_060_000,
            bars=[{"open_time_ms": 1_700_000_000_000, "close_time_ms": 1_700_000_120_000}],
            source_id="test", close_time_semantics="exclusive",
        )


def test_ohlcv_fallback_uses_next_venue_without_merging_sources():
    window = HistoricalWindow(1_700_000_000_000, 1_700_000_120_000, 1_700_000_120_000)
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        if "data.binance.vision" in url:
            raise HistoricalSourceError("archive unavailable")
        return _json_bytes({"retCode": 0, "result": {
            "category": "spot", "symbol": "ETHUSDT", "list": [
                ["1700000060000", "10", "11", "9", "10.5", "2", "21"],
                ["1700000000000", "9", "10", "8", "10", "1", "10"],
            ]
        }})

    out = fetch_historical_ohlcv_with_fallback(
        "ETHUSDT", 60_000, window,
        source_order=("binance_vision", "bybit_v5_historical"),
        bybit_interval="1", bybit_category="spot", transport=transport,
    )
    assert out["provider"] == "bybit_v5_historical"
    assert out["close_time_semantics"] == "exclusive"
    assert out["interior_gap_count"] == 0
    assert len(out["rows"]) == 2
    assert out["attempts"][0]["provider"] == "binance_vision"
    assert out["attempts"][0]["status"] == "unavailable"
    assert len(calls) == 2


def test_coinmetrics_community_onchain_adapter_bounds_history_and_applies_publication_lag():
    start = 1_704_067_200_000  # 2024-01-01 UTC
    end = start + 4 * 86_400_000
    observed = end + 3 * 86_400_000
    window = HistoricalWindow(start, end, observed)
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        return _json_bytes({"data": [
            {"asset": "btc", "time": "2024-01-01", "AdrActCnt": "100", "TxCnt": "200"},
            {"asset": "btc", "time": "2024-01-02", "AdrActCnt": "110", "TxCnt": "220"},
            {"asset": "btc", "time": "2024-01-03", "AdrActCnt": "120", "TxCnt": "240"},
            {"asset": "btc", "time": "2024-01-04", "AdrActCnt": "130", "TxCnt": "260"},
        ]})

    out = fetch_coinmetrics_community_onchain_metrics(
        "BTC", ["AdrActCnt", "TxCnt"], window, chain_id="bitcoin",
        metric_units={"AdrActCnt": "addresses_per_day", "TxCnt": "transactions_per_day"},
        transport=transport,
    )
    assert out["provider"] == "coinmetrics_community"
    assert out["historical_only"] is True and out["live_stream_used"] is False
    assert len(out["observations"]) == 8
    assert len(out["eligible_observations"]) == 8
    assert out["excluded_not_yet_available"] == 0
    assert all(row["available_at_ms"] >= row["period_end_ms"] for row in out["observations"])
    assert "assets=btc" in calls[0] and "frequency=1d" in calls[0]
    assert "metrics=AdrActCnt%2CTxCnt" in calls[0]


def test_coinmetrics_community_onchain_adapter_uses_bounded_pagination():
    start = 1_704_067_200_000
    window = HistoricalWindow(start, start + 3 * 86_400_000, start + 5 * 86_400_000)
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        if len(calls) == 1:
            return _json_bytes({"data": [
                {"asset": "btc", "time": "2024-01-01", "AdrActCnt": "100"},
            ], "next_page_token": "next-1"})
        return _json_bytes({"data": [
            {"asset": "btc", "time": "2024-01-02", "AdrActCnt": "110"},
        ]})

    out = fetch_coinmetrics_community_onchain_metrics(
        "btc", ["AdrActCnt"], window, chain_id="bitcoin",
        metric_units={"AdrActCnt": "addresses_per_day"},
        transport=transport,
    )
    assert len(calls) == 2
    assert "next_page_token=next-1" in calls[1]
    assert len(out["observations"]) == 2
    assert out["page_count"] == 2


def test_coinmetrics_community_onchain_adapter_rejects_unexpected_asset_and_bad_metric_policy():
    start = 1_704_067_200_000
    window = HistoricalWindow(start, start + 2 * 86_400_000, start + 5 * 86_400_000)

    def wrong_asset(url, headers, timeout):
        return _json_bytes({"data": [
            {"asset": "eth", "time": "2024-01-01", "AdrActCnt": "100"},
        ]})

    with pytest.raises(HistoricalSourceError, match="unexpected asset"):
        fetch_coinmetrics_community_onchain_metrics(
            "btc", ["AdrActCnt"], window, chain_id="bitcoin",
            metric_units={"AdrActCnt": "addresses_per_day"}, transport=wrong_asset,
        )

    with pytest.raises(ValueError, match="invalid Coin Metrics"):
        fetch_coinmetrics_community_onchain_metrics(
            "btc", ["AdrActCnt"], window, chain_id="bitcoin",
            metric_units={}, transport=wrong_asset,
        )


def test_coinmetrics_community_onchain_adapter_excludes_data_not_yet_published_asof():
    start = 1_704_067_200_000
    window = HistoricalWindow(start, start + 2 * 86_400_000, start + 2 * 86_400_000)

    def transport(url, headers, timeout):
        return _json_bytes({"data": [
            {"asset": "btc", "time": "2024-01-01", "AdrActCnt": "100"},
            {"asset": "btc", "time": "2024-01-02", "AdrActCnt": "110"},
        ]})

    out = fetch_coinmetrics_community_onchain_metrics(
        "btc", ["AdrActCnt"], window, chain_id="bitcoin",
        metric_units={"AdrActCnt": "addresses_per_day"},
        publication_lag_ms=86_400_000, transport=transport,
    )
    assert len(out["observations"]) == 2
    assert len(out["eligible_observations"]) == 1
    assert out["excluded_not_yet_available"] == 1


def test_blockchain_com_onchain_adapter_parses_daily_btc_points_and_applies_availability_lag():
    start = 1_704_067_200_000
    end = start + 3 * 86_400_000
    window = HistoricalWindow(start, end, end + 2 * 86_400_000)
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        return _json_bytes({
            "status": "ok", "name": "Unique Addresses Used", "period": "day",
            "values": [
                {"x": start // 1000, "y": 1000},
                {"x": (start + 86_400_000) // 1000, "y": 1100},
                {"x": (start + 2 * 86_400_000) // 1000, "y": 1200},
            ],
        })

    out = fetch_blockchain_com_charts_onchain_metrics(
        "BTC", ["unique_addresses_used"], window, transport=transport,
    )
    assert out["provider"] == "blockchain_com_charts"
    assert len(out["observations"]) == 3
    assert len(out["eligible_observations"]) == 3
    assert all(row["metric"] == "unique_addresses_used" for row in out["observations"])
    assert all(row["source_id"] == "blockchain_com_charts" for row in out["observations"])
    assert "n-unique-addresses" in calls[0]
    assert "sampled=false" in calls[0]


def test_blockchain_com_onchain_adapter_rejects_non_btc_and_unsupported_metrics():
    start = 1_704_067_200_000
    window = HistoricalWindow(start, start + 2 * 86_400_000, start + 4 * 86_400_000)

    with pytest.raises(ValueError, match="supports BTC"):
        fetch_blockchain_com_charts_onchain_metrics(
            "eth", ["unique_addresses_used"], window,
            transport=lambda *_: _json_bytes({"values": []}),
        )
    with pytest.raises(ValueError, match="supports BTC"):
        fetch_blockchain_com_charts_onchain_metrics(
            "btc", ["active_addresses"], window,
            transport=lambda *_: _json_bytes({"values": []}),
        )


def test_lesson23_historical_payload_builder_connects_two_sources_to_genesis_runner():
    start = 1_704_067_200_000
    end = start + 3 * 86_400_000
    observed = end + 2 * 86_400_000
    window = HistoricalWindow(start, end, observed)

    def transport(url, headers, timeout):
        if "community-api.coinmetrics.io" in url:
            return _json_bytes({"data": [
                {"asset": "btc", "time": "2024-01-01", "AdrActCnt": "100", "TxCnt": "200"},
                {"asset": "btc", "time": "2024-01-02", "AdrActCnt": "120", "TxCnt": "240"},
                {"asset": "btc", "time": "2024-01-03", "AdrActCnt": "140", "TxCnt": "280"},
            ]})
        if "api.blockchain.info" in url:
            return _json_bytes({"status": "ok", "period": "day", "values": [
                {"x": start // 1000, "y": 1000},
                {"x": (start + 86_400_000) // 1000, "y": 1200},
                {"x": (start + 2 * 86_400_000) // 1000, "y": 1400},
            ]})
        raise AssertionError(f"unexpected provider URL: {url}")

    policy = {
        "required_metrics": ["AdrActCnt", "TxCnt", "unique_addresses_used"],
        "current_period_count": 1, "baseline_period_count": 1,
        "min_samples_per_window": 1, "max_age_ms": 10 * 86_400_000,
        "positive_change_pct": 10.0, "negative_change_pct": 10.0,
    }
    payload = build_lesson23_historical_payload(
        "btc", "bitcoin", window,
        coinmetrics_metrics=["AdrActCnt", "TxCnt"],
        coinmetrics_units={
            "AdrActCnt": "addresses_per_day", "TxCnt": "transactions_per_day",
        },
        blockchain_metrics=["unique_addresses_used"], policy=policy,
        transport=transport,
    )
    brain = run_lessons_21_to_24(
        {"lesson_23_payload": payload}, observed_at_ms=observed,
    )
    lesson = brain["lessons"]["23"]
    assert payload["historical_only"] is True
    assert payload["live_stream_used"] is False
    assert payload["source_errors"] == {}
    assert set(payload["source_reports"]) == {
        "coinmetrics_community", "blockchain_com_charts",
    }
    assert lesson["status"] == "available"
    assert lesson["source_ids"] == [
        "blockchain_com_charts", "coinmetrics_community",
    ]
    assert lesson["metric_period_alignment_valid"] is True
