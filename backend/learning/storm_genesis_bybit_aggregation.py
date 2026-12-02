"""Deterministic Bybit trade-to-bar aggregation for historical Genesis replay."""
from __future__ import annotations
import argparse, csv, hashlib, json, math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

INTERVALS={"1m":60,"5m":300,"15m":900,"30m":1800,"1h":3600,"4h":14400,"12h":43200,"1d":86400}

def _hash(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def aggregate_bybit_trades_to_bars(input_csv, output_csv, *, timeframe, expected_market_type=None, start_date="2015-01-01"):
    """Aggregate normalized trade ticks into UTC bars with side/count metadata.
    Inverse contract units are never mislabeled as base-asset volume.
    """
    if timeframe not in INTERVALS: raise ValueError("unsupported_timeframe")
    source,output=Path(input_csv),Path(output_csv)
    if not source.is_file(): raise FileNotFoundError(str(source))
    start=datetime.fromisoformat(start_date.replace("Z","+00:00"))
    if start.tzinfo is None: start=start.replace(tzinfo=timezone.utc)
    cutoff=start.astimezone(timezone.utc).timestamp()
    interval=INTERVALS[timeframe]
    required={"trade_id","asset_id","symbol","timestamp","available_at","price","quantity","quantity_unit","side","source","venue","market_type","quote","availability_model"}
    groups=defaultdict(list); seen=set(); read=accepted=skipped=rejected=duplicate_ids=0; issues=[]; identity=None
    with source.open("r",encoding="utf-8-sig",newline="") as stream:
        reader=csv.DictReader(stream)
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)): raise ValueError("normalized_trade_contract_missing_fields")
        for line,row in enumerate(reader,2):
            read+=1
            try:
                tid=row["trade_id"].strip(); asset=row["asset_id"].strip(); symbol=row["symbol"].strip().upper()
                quote=row["quote"].strip().upper(); venue=row["venue"].strip().upper()
                market=row["market_type"].strip().lower(); unit=row["quantity_unit"].strip()
                side=row["side"].strip().lower(); ts=float(row["timestamp"]); avail=float(row["available_at"])
                price=float(row["price"]); qty=float(row["quantity"]); model=row["availability_model"].strip()
                src=row["source"].strip()
                if not all((tid,asset,symbol,quote,venue,model,src)): raise ValueError("empty_trade_identity")
                if market not in {"spot","linear","inverse"}: raise ValueError("unsupported_market_type")
                if expected_market_type and market!=expected_market_type: raise ValueError("market_type_mismatch")
                expected_unit="quote_contract_units" if market=="inverse" else "base_asset"
                if unit!=expected_unit: raise ValueError("quantity_unit_market_mismatch")
                if side not in {"buy","sell"}: raise ValueError("invalid_side")
                if not all(math.isfinite(x) for x in (ts,avail,price,qty)): raise ValueError("non_finite_trade")
                if ts<=0 or avail<ts or price<=0 or qty<=0: raise ValueError("invalid_trade_values")
                if ts<cutoff: skipped+=1; continue
                if tid in seen:
                    duplicate_ids += 1
                    raise ValueError("duplicate_trade_id")
                seen.add(tid)
                current=(asset,symbol,quote,venue,market,unit,src,model)
                if identity is None: identity=current
                elif current!=identity: raise ValueError("mixed_instrument_or_source_file")
                bucket=math.floor(ts/interval)*interval
                groups[bucket].append((ts,line,price,qty,side))
                accepted+=1
            except (ValueError,TypeError,KeyError,OverflowError) as exc:
                rejected+=1
                if len(issues)<100: issues.append({"line":line,"issue":str(exc)})
    fields=["asset_id","symbol","timestamp","available_at","open","high","low","close","volume","total_quantity","quantity_unit","buy_volume","sell_volume","buy_quantity","sell_quantity","trade_count","buy_trade_count","sell_trade_count","source","venue","market_type","quote","timeframe","availability_model","source_trade_count"]
    output.parent.mkdir(parents=True,exist_ok=True); bars=0
    with output.open("w",encoding="utf-8",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=fields); writer.writeheader()
        for bucket in sorted(groups):
            ticks=sorted(groups[bucket],key=lambda x:(x[0],x[1]))
            prices=[x[2] for x in ticks]; buys=[x for x in ticks if x[4]=="buy"]; sells=[x for x in ticks if x[4]=="sell"]
            total=math.fsum(x[3] for x in ticks); bq=math.fsum(x[3] for x in buys); sq=math.fsum(x[3] for x in sells)
            inverse=identity[5]=="quote_contract_units"; end=bucket+interval
            writer.writerow({"asset_id":identity[0],"symbol":identity[1],"timestamp":bucket,"available_at":end,
                "open":prices[0],"high":max(prices),"low":min(prices),"close":prices[-1],
                "volume":"" if inverse else total,"total_quantity":total,"quantity_unit":identity[5],
                "buy_volume":"" if inverse else bq,"sell_volume":"" if inverse else sq,
                "buy_quantity":bq,"sell_quantity":sq,"trade_count":len(ticks),
                "buy_trade_count":len(buys),"sell_trade_count":len(sells),"source":identity[6],
                "venue":identity[3],"market_type":identity[4],"quote":identity[2],"timeframe":timeframe,
                "availability_model":"bar_close_from_execution_timestamp_proxy","source_trade_count":len(ticks)})
            bars+=1
    report={"schema_version":"storm-genesis-bybit-trade-bars-v1","provider":"bybit_public_archive",
        "input_file":source.name,"input_sha256":_hash(source),"output_file":output.name,"output_sha256":_hash(output),
        "timeframe":timeframe,"rows_read":read,"trades_accepted":accepted,"trades_skipped_before_start":skipped,
        "trades_rejected":rejected,"bars_written":bars,"duplicate_trade_ids_rejected":duplicate_ids,
        "market_type":identity[4] if identity else expected_market_type,"quantity_unit":identity[5] if identity else None,
        "inverse_base_volume_emitted":bool(identity and identity[5]!="quote_contract_units"),
        "receive_time_available":False,"live_network_used":False,"issues_sample":issues,
        "generated_at_utc":datetime.now(timezone.utc).isoformat()}
    output.with_suffix(output.suffix+".manifest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    return report

def main():
    p=argparse.ArgumentParser(description="Aggregate normalized Bybit trades into historical bars")
    p.add_argument("input"); p.add_argument("output"); p.add_argument("--timeframe",required=True,choices=sorted(INTERVALS))
    p.add_argument("--market-type",choices=("spot","linear","inverse")); p.add_argument("--start-date",default="2015-01-01")
    a=p.parse_args()
    print(json.dumps(aggregate_bybit_trades_to_bars(a.input,a.output,timeframe=a.timeframe,expected_market_type=a.market_type,start_date=a.start_date),ensure_ascii=False,indent=2))
if __name__=="__main__": main()
