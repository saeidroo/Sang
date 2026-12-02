import csv, json, pytest
from backend.learning.storm_genesis_bybit_aggregation import aggregate_bybit_trades_to_bars
FIELDS=["trade_id","asset_id","symbol","timestamp","available_at","price","quantity","quantity_unit","side","source","venue","market_type","quote","availability_model"]
def write(path,rows):
    with path.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=FIELDS); w.writeheader(); w.writerows(rows)
def tick(tid,ts,price,qty,side,market="linear",unit="base_asset"):
    return {"trade_id":tid,"asset_id":"bitcoin","symbol":"BTCUSDT","timestamp":ts,"available_at":ts,"price":price,"quantity":qty,"quantity_unit":unit,"side":side,"source":"bybit_public_trade_archive","venue":"BYBIT","market_type":market,"quote":"USDT","availability_model":"execution_timestamp_proxy_not_receive_time"}
def test_ohlc_side_volumes_and_counts(tmp_path):
    src,out=tmp_path/"ticks.csv",tmp_path/"bars.csv"
    write(src,[tick("a",1600000001,100,2,"buy"),tick("b",1600000005,102,3,"sell"),tick("c",1600000010,99,1,"buy")])
    report=aggregate_bybit_trades_to_bars(src,out,timeframe="1m")
    with out.open(newline="",encoding="utf-8") as f: row=next(csv.DictReader(f))
    assert report["trades_accepted"]==3 and report["bars_written"]==1
    assert [float(row[k]) for k in ("open","high","low","close")]==[100,102,99,99]
    assert float(row["volume"])==6 and float(row["buy_volume"])==3 and float(row["sell_volume"])==3
    assert (row["trade_count"],row["buy_trade_count"],row["sell_trade_count"])==("3","2","1")
    assert float(row["available_at"])==float(row["timestamp"])+60
    assert report["receive_time_available"] is False
    assert json.loads((tmp_path/"bars.csv.manifest.json").read_text())["live_network_used"] is False
def test_duplicate_ids_and_mixed_instrument_rejected(tmp_path):
    src=tmp_path/"ticks.csv"
    write(src,[tick("same",1600000001,100,1,"buy"),tick("same",1600000002,101,1,"sell"),{**tick("other",1600000003,102,1,"buy"),"symbol":"ETHUSDT"}])
    r=aggregate_bybit_trades_to_bars(src,tmp_path/"bars.csv",timeframe="1m")
    assert r["trades_accepted"]==1 and r["trades_rejected"]==2 and r["duplicate_trade_ids_rejected"]==1
def test_inverse_units_not_mislabeled_as_base_volume(tmp_path):
    src=tmp_path/"inverse.csv"
    write(src,[tick("i1",1600000001,10000,100,"buy","inverse","quote_contract_units"),tick("i2",1600000002,10001,50,"sell","inverse","quote_contract_units")])
    r=aggregate_bybit_trades_to_bars(src,tmp_path/"bars.csv",timeframe="1m")
    with (tmp_path/"bars.csv").open(newline="",encoding="utf-8") as f: row=next(csv.DictReader(f))
    assert row["volume"]==row["buy_volume"]==row["sell_volume"]==""
    assert float(row["total_quantity"])==150 and row["quantity_unit"]=="quote_contract_units"
    assert r["inverse_base_volume_emitted"] is False
def test_market_quantity_unit_mismatch_rejected(tmp_path):
    src=tmp_path/"bad.csv"; write(src,[tick("x",1600000001,100,1,"buy","inverse","base_asset")])
    r=aggregate_bybit_trades_to_bars(src,tmp_path/"bars.csv",timeframe="1m")
    assert r["trades_rejected"]==1 and r["bars_written"]==0
def test_invalid_timeframe(tmp_path):
    with pytest.raises(ValueError,match="unsupported_timeframe"):
        aggregate_bybit_trades_to_bars(tmp_path/"missing.csv",tmp_path/"out.csv",timeframe="2m")

def test_duplicate_counter_is_not_limited_by_issue_sample(tmp_path):
    src=tmp_path/"many_duplicates.csv"
    rows=[tick("repeat",1600000001,100,1,"buy")]
    rows.extend(tick("repeat",1600000002+i,100,1,"buy") for i in range(125))
    write(src,rows)
    report=aggregate_bybit_trades_to_bars(src,tmp_path/"bars.csv",timeframe="1m")
    assert report["trades_accepted"]==1
    assert report["trades_rejected"]==125
    assert report["duplicate_trade_ids_rejected"]==125
    assert len(report["issues_sample"])==100


def test_rejected_mixed_instrument_row_does_not_reserve_its_trade_id(tmp_path):
    src = tmp_path / "mixed_then_valid.csv"
    rows = [
        tick("first", 1600000001, 100, 1, "buy"),
        {**tick("recoverable", 1600000002, 101, 2, "sell"), "symbol": "ETHUSDT"},
        tick("recoverable", 1600000003, 102, 3, "buy"),
    ]
    write(src, rows)
    report = aggregate_bybit_trades_to_bars(src, tmp_path / "bars.csv", timeframe="1m")
    with (tmp_path / "bars.csv").open(newline="", encoding="utf-8") as stream:
        bars = list(csv.DictReader(stream))
    assert report["trades_accepted"] == 2
    assert report["trades_rejected"] == 1
    assert report["duplicate_trade_ids_rejected"] == 0
    assert len(bars) == 1
    assert bars[0]["trade_count"] == "2"
    assert float(bars[0]["volume"]) == 4
