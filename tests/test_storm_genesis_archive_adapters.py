import csv
import json
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_archive_adapters import (
    normalize_kraken_ohlcvt, normalize_binance_vision_klines,
)


def test_normalizes_kraken_headerless_ohlcvt_and_sets_availability(tmp_path):
    source = tmp_path / "XBTUSD_1.csv"
    source.write_text(
        "1420070400,300,310,290,305,12.5,100\n"
        "1420070460,305,315,300,310,8.0,80\n",
        encoding="utf-8",
    )
    output = tmp_path / "normalized.csv"
    report = normalize_kraken_ohlcvt(
        source, output, asset_id="bitcoin", symbol="XBTUSD",
        quote="USD", timeframe="1m",
    )
    with output.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert report["rows_written"] == 2
    assert report["rows_rejected"] == 0
    assert rows[0]["source"] == "kraken_ohlcvt_archive"
    assert rows[0]["available_at"] == str(1420070460)
    assert rows[0]["availability_model"] == "candle_close_utc"\n    assert rows[0]["trade_count"] == "100"
    manifest = json.loads((tmp_path / "normalized.csv.manifest.json").read_text())
    assert manifest["input_sha256"]
    assert manifest["output_sha256"]
    assert manifest["live_network_used"] is False


def test_rejects_bad_ohlc_duplicate_and_unaligned_rows(tmp_path):
    source = tmp_path / "bad.csv"
    source.write_text(
        "1420070400,300,310,290,305,12.5,100\n"
        "1420070400,300,310,290,305,12.5,100\n"
        "1420070480,300,310,290,305,12.5,100\n"
        "1420070520,300,290,295,305,12.5,100\n",
        encoding="utf-8",
    )
    report = normalize_kraken_ohlcvt(
        source, tmp_path / "out.csv", asset_id="bitcoin",
        symbol="XBTUSD", quote="USD", timeframe="1m",
    )
    assert report["rows_written"] == 1
    assert report["rows_rejected"] == 3


def test_reads_single_csv_from_zip_archive(tmp_path):
    archive = tmp_path / "kraken.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("XBTUSD_1.csv", "1420070400,300,310,290,305,12.5,100\n")
    output = tmp_path / "from_zip.csv"
    report = normalize_kraken_ohlcvt(
        archive, output, asset_id="bitcoin", symbol="XBTUSD",
        quote="USD", timeframe="1m",
    )
    assert report["rows_written"] == 1


def test_requires_explicit_zip_member_when_archive_has_multiple_csvs(tmp_path):
    archive = tmp_path / "multi.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("a.csv", "1420070400,300,310,290,305,302,12.5,100\n")
        zf.writestr("b.csv", "1420070460,305,315,300,310,8,80\n")
    with pytest.raises(ValueError, match="zip_member_required"):
        normalize_kraken_ohlcvt(
            archive, tmp_path / "out.csv", asset_id="bitcoin",
            symbol="XBTUSD", quote="USD", timeframe="1m",
        )


def test_rejects_unknown_interval_and_missing_asset_identity(tmp_path):
    source = tmp_path / "empty.csv"
    source.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported_timeframe"):
        normalize_kraken_ohlcvt(
            source, tmp_path / "out.csv", asset_id="bitcoin",
            symbol="XBTUSD", quote="USD", timeframe="2m",
        )
    with pytest.raises(ValueError, match="asset_id_required"):
        normalize_kraken_ohlcvt(
            source, tmp_path / "out.csv", asset_id="",
            symbol="XBTUSD", quote="USD", timeframe="1m",
        )



def test_normalizes_binance_millisecond_and_microsecond_klines(tmp_path):
    source = tmp_path / "BTCUSDT-1m.csv"
    source.write_text(
        "1420070400000,300,310,290,305,12.5,1420070459999,3812.5,100,6,1800,0\n"
        "1420070460000000,305,315,300,310,8.0,1420070519999999,2480,80,4,1240,0\n",
        encoding="utf-8",
    )
    output = tmp_path / "binance-normalized.csv"
    report = normalize_binance_vision_klines(
        source, output, asset_id="bitcoin", symbol="BTCUSDT",
        quote="USDT", timeframe="1m",
    )
    with output.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert report["rows_written"] == 2
    assert report["rows_rejected"] == 0
    assert rows[0]["timestamp"] == "1420070400.0"
    assert rows[0]["available_at"] == "1420070460.0"
    assert rows[1]["available_at"] == "1420070520.0"
    assert rows[0]["source"] == "binance_vision"\n    assert rows[0]["trade_count"] == "100"


def test_rejects_bad_binance_kline_shape_and_market_type(tmp_path):
    source = tmp_path / "bad-binance.csv"
    source.write_text("1420070400000,300,310,290,305,12.5\n", encoding="utf-8")
    report = normalize_binance_vision_klines(
        source, tmp_path / "out.csv", asset_id="bitcoin",
        symbol="BTCUSDT", quote="USDT", timeframe="1m",
    )
    assert report["rows_written"] == 0
    assert report["rows_rejected"] == 1
    with pytest.raises(ValueError, match="unsupported_market_type"):
        normalize_binance_vision_klines(
            source, tmp_path / "out2.csv", asset_id="bitcoin",
            symbol="BTCUSDT", quote="USDT", timeframe="1m",
            market_type="options",
        )
