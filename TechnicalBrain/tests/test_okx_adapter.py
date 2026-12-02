from technical_brain.adapters.okx import OKXProviderError, fetch_okx_history_ohlcv

BASE = 1_704_067_200_000

def row(ts, confirm="1"):
    return [str(ts), "10", "12", "9", "11", "100", "1000", "1000", confirm]

def response(rows, code="0", msg=""):
    return {"code": code, "msg": msg, "data": rows}

def call(**kw):
    args = dict(symbol="BTC-USDT", timeframe="1m", market_type="spot",
        start_time_ms=BASE, end_time_ms=BASE+120_000, as_of_ms=BASE+120_000,
        transport=lambda *_: response([row(BASE+60_000), row(BASE)]))
    args.update(kw)
    return fetch_okx_history_ohlcv(**args)

def test_okx_maps_history_rows_and_uppercases_symbol():
    calls=[]
    result=fetch_okx_history_ohlcv(symbol="btc-usdt",timeframe="1m",market_type="spot",
        start_time_ms=BASE,end_time_ms=BASE+120_000,as_of_ms=BASE+120_000,
        transport=lambda url,p,t:(calls.append((url,p,t)) or response([row(BASE+60_000),row(BASE)])))
    assert result.request is not None and result.symbol=="BTC-USDT"
    assert [c.open_time_ms for c in result.request.candles]==[BASE,BASE+60_000]
    assert calls[0][0].endswith("/api/v5/market/history-candles")
    assert calls[0][1]["after"]==BASE+120_001

def test_okx_backward_pagination_uses_oldest_timestamp():
    calls=[]
    def transport(url,p,t):
        calls.append(dict(p))
        return response([row(BASE+120_000),row(BASE+60_000)]) if len(calls)==1 else response([row(BASE)])
    r=call(end_time_ms=BASE+180_000,as_of_ms=BASE+180_000,limit=2,transport=transport)
    assert r.request is not None and r.pages==2 and r.accepted_rows==3
    assert calls[1]["after"]==BASE+60_000

def test_okx_excludes_unconfirmed_rows_but_keeps_confirmed():
    r=call(transport=lambda *_:response([row(BASE+60_000,"0"),row(BASE)]))
    assert r.request is not None and r.received_rows==2 and r.accepted_rows==1
    assert any("OKX_UNCONFIRMED_CANDLE_EXCLUDED" in w for w in r.warnings)

def test_okx_open_candle_is_removed_by_shared_cutoff():
    r=call(as_of_ms=BASE+30_000,transport=lambda *_:response([row(BASE)]))
    assert r.request is None and r.errors==("NO_USABLE_CLOSED_CANDLES",)

def test_okx_market_type_is_explicit_and_preserved():
    r=call(symbol="BTC-USDT-SWAP",market_type="swap")
    assert r.request is not None and r.market_type=="swap"

def test_okx_utc_daily_and_weekly_bars_map_to_fixed_intervals():
    d=call(timeframe="1Dutc",end_time_ms=BASE+86_400_000,as_of_ms=BASE+86_400_000,
        transport=lambda *_:response([row(BASE)]))
    w=call(timeframe="1Wutc",end_time_ms=BASE+604_800_000,as_of_ms=BASE+604_800_000,
        transport=lambda *_:response([row(BASE)]))
    assert d.request is not None and d.timeframe=="1d"
    assert d.request.candles[0].close_time_ms==BASE+86_400_000-1
    assert w.request is not None and w.timeframe=="1w"

def test_okx_malformed_rows_are_isolated_and_counted():
    r=call(transport=lambda *_:response([["bad"],row(BASE)]))
    assert r.request is not None and r.received_rows==2 and r.accepted_rows==1
    assert any("OKX_ROW_MALFORMED" in w for w in r.warnings)

def test_okx_nonzero_api_code_is_reported():
    r=call(transport=lambda *_:response([],code="51000",msg="bad parameter"))
    assert r.request is None and "OKX_API_51000" in r.errors[0]

def test_okx_api_rate_limit_code_retries_with_bounded_backoff():
    calls=[]; delays=[]
    def transport(*_):
        calls.append(1)
        return response([],code="50011") if len(calls)==1 else response([row(BASE)])
    r=call(transport=transport,sleep=delays.append,backoff_seconds=.25)
    assert r.request is not None and len(calls)==2 and delays==[.25]

def test_okx_http_429_retries():
    calls=[]; delays=[]
    def transport(*_):
        calls.append(1)
        if len(calls)==1: raise OKXProviderError("limited",status_code=429)
        return response([row(BASE)])
    r=call(transport=transport,sleep=delays.append,backoff_seconds=.2)
    assert r.request is not None and len(calls)==2 and delays==[.2]

def test_okx_network_retries_are_bounded():
    calls=[]
    def transport(*_):
        calls.append(1); raise OKXProviderError("offline")
    r=call(transport=transport,max_retries=1,sleep=lambda _:None)
    assert r.request is None and len(calls)==2 and r.errors==("offline",)

def test_okx_rejects_unsupported_market_interval_and_monthly_bar():
    common=dict(symbol="BTC-USDT",start_time_ms=BASE,end_time_ms=BASE+60_000,
        as_of_ms=BASE+60_000,transport=lambda *_:response([]))
    a=fetch_okx_history_ohlcv(timeframe="1m",market_type="option",**common)
    b=fetch_okx_history_ohlcv(timeframe="2m",market_type="spot",**common)
    c=fetch_okx_history_ohlcv(timeframe="1Mutc",market_type="spot",**common)
    assert a.errors==("OKX_MARKET_TYPE_UNSUPPORTED",)
    assert b.errors==("OKX_INTERVAL_UNSUPPORTED",) and c.errors==("OKX_INTERVAL_UNSUPPORTED",)

def test_okx_rejects_invalid_window_and_limit():
    a=call(end_time_ms=BASE-1)
    b=call(limit=101)
    assert a.errors==("TIME_WINDOW_INVALID",) and b.errors==("REQUEST_LIMITS_INVALID",)

def test_okx_rejects_non_finite_retry_timing():
    import math
    r=call(timeout=math.inf)
    assert r.errors==("REQUEST_LIMITS_INVALID",)

def test_okx_rejects_missing_data_list():
    r=call(transport=lambda *_:{"code":"0","msg":"","data":None})
    assert r.request is None and r.errors==("OKX_RESPONSE_LIST_INVALID",)

def test_okx_transport_timeout_is_reported():
    import technical_brain.adapters.okx as adapter
    original=adapter.urlopen
    adapter.urlopen=lambda *a,**k: (_ for _ in ()).throw(TimeoutError("timed out"))
    try:
        r=fetch_okx_history_ohlcv(symbol="BTC-USDT",timeframe="1m",market_type="spot",
            start_time_ms=BASE,end_time_ms=BASE+60_000,as_of_ms=BASE+60_000,max_retries=0)
    finally: adapter.urlopen=original
    assert r.request is None and "OKX_NETWORK_ERROR:TimeoutError" in r.errors[0]

def test_okx_fractional_timestamp_is_not_truncated():
    r=call(transport=lambda *_:response([["1704067200000.5","10","12","9","11","100","100","100","1"]]))
    assert r.request is None and r.errors==("OKX_PAGE_HAS_NO_VALID_TIMESTAMPS",)

def test_okx_pagination_cursor_must_advance():
    calls=[]
    def transport(url,p,t):
        calls.append(dict(p)); return response([row(BASE+60_000),row(BASE+60_000)])
    r=call(limit=2,end_time_ms=BASE+180_000,as_of_ms=BASE+180_000,transport=transport)
    assert r.request is None and r.errors==("OKX_PAGINATION_CURSOR_DID_NOT_ADVANCE",)
    assert len(calls)==1
