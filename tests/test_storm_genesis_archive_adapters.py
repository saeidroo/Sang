import csv
import json
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_archive_adapters import (
    normalize_kraken_ohlcvt, normalize_binance_vision_klines,
    normalize_bybit_public_trades,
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
    assert rows[0]["availability_model"] == "candle_close_utc"
    assert rows[0]["trade_count"] == "100"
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
    assert rows[0]["source"] == "binance_vision"
    assert rows[0]["trade_count"] == "100"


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



def test_normalizes_bybit_linear_gzip_trades_without_claiming_receive_time(tmp_path):
    import gzip

    source = tmp_path / "BTCUSDT2020-03-25.csv.gz"
    payload = (
        "timestamp,symbol,side,size,price,tickDirection,trdMatchID,grossValue,homeNotional,foreignNotional\n"
        "1590710399.365,BTCUSDT,Buy,0.5,9572.0,ZeroMinusTick,trade-1,4786,0.5,4786\n"
        "1590710399.875,BTCUSDT,Sell,0.25,9573.0,PlusTick,trade-2,2393.25,0.25,2393.25\n"
    )
    with gzip.open(source, "wt", encoding="utf-8", newline="") as stream:
        stream.write(payload)
    output = tmp_path / "bybit-trades.csv"
    report = normalize_bybit_public_trades(
        source, output, asset_id="bitcoin", symbol="BTCUSDT",
        quote="USDT", market_type="linear",
    )
    with output.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert report["rows_written"] == 2
    assert report["rows_rejected"] == 0
    assert rows[0]["timestamp"] == "1590710399.365"
    assert rows[0]["side"] == "buy"
    assert rows[0]["quantity_unit"] == "base_asset"
    assert rows[0]["asset_id"] == "bitcoin"
    assert rows[0]["availability_model"] == "execution_timestamp_proxy_not_receive_time"
    assert report["receive_time_available"] is False
    assert report["live_network_used"] is False


def test_normalizes_bybit_spot_millisecond_trades_and_rejects_bad_rows(tmp_path):
    source = tmp_path / "BTCUSDT_2022-11-10.csv"
    source.write_text(
        "id,timestamp,price,volume,side\n"
        "spot-1,1668038400123,16000,0.01,buy\n"
        "spot-2,1668038401123,0,0.02,sell\n"
        "spot-3,1668038402123,16001,0.03,hold\n"
        "spot-4,1668038403123.5,16002,0.04,buy\n",
        encoding="utf-8",
    )
    output = tmp_path / "spot-normalized.csv"
    report = normalize_bybit_public_trades(
        source, output, asset_id="bitcoin", symbol="BTCUSDT",
        quote="USDT", market_type="spot",
    )
    with output.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert report["rows_written"] == 1
    assert report["rows_rejected"] == 3
    assert rows[0]["timestamp"] == "1668038400.123"
    assert rows[0]["quantity_unit"] == "base_asset"


def test_bybit_archive_rejects_wrong_symbol_or_schema(tmp_path):
    source = tmp_path / "wrong.csv"
    source.write_text(
        "timestamp,symbol,side,size,trdMatchID\n"
        "1590710399.365,ETHUSDT,Buy,1,100,trade-1\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid_bybit_derivatives_trade_header"):
        normalize_bybit_public_trades(
            source, tmp_path / "out.csv", asset_id="ethereum",
            symbol="ETHUSDT", quote="USDT", market_type="linear",
        )



def test_bybit_archive_rejects_duplicate_header_names(tmp_path):
    source = tmp_path / "duplicate.csv"
    source.write_text(
        "id,timestamp,price,volume,side,side\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate_or_empty_bybit_header"):
        normalize_bybit_public_trades(
            source, tmp_path / "out.csv", asset_id="bitcoin",
            symbol="BTCUSDT", quote="USDT", market_type="spot",
        )


def test_bybit_archive_cli_dispatches_to_bybit_normalizer(tmp_path, monkeypatch, capsys):
    source = tmp_path / "BTCUSDT.csv"
    source.write_text(
        "timestamp,symbol,side,size,price,tickDirection,trdMatchID,grossValue,homeNotional,foreignNotional,RPI\\n"
        "1590710399.365,BTCUSDT,Buy,0.5,9572,PlusTick,cli-trade,4786,0.5,4786,0\\n",
        encoding="utf-8",
    )
    output = tmp_path / "normalized.csv"
    monkeypatch.setattr(
        "sys.argv",
        [
            "storm_genesis_archive_adapters", str(source), str(output),
            "--provider", "bybit", "--asset-id", "bitcoin", "--symbol", "BTCUSDT",
            "--quote", "USDT", "--market-type", "linear",
        ],
    )
    from backend.learning.storm_genesis_archive_adapters import main
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["provider"] == "bybit_public_archive"
    assert report["rows_written"] == 1
    assert report["live_network_used"] is False
    assert output.exists()
