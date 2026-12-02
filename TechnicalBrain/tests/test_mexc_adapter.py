from technical_brain.adapters.mexc import MEXCProviderError, fetch_mexc_spot_ohlcv

BASE=1_704_067_200_000

def row(ts, close_ts=None):
    # MEXC documents closeTime at the next interval boundary (exclusive).
    return [ts,"10","12","9","11","100",close_ts if close_ts is not None else ts+60_000,"1000"]

def call(**kw):
    args=dict(symbol="BTCUSDT",timeframe="1m",start_time_ms=BASE,end_time_ms=BASE+120_000,
        as_of_ms=BASE+120_000,transport=lambda *_:[row(BASE),row(BASE+60_000)])
    args.update(kw)
    return fetch_mexc_spot_ohlcv(**args)

def test_mexc_maps_spot_rows_and_normalizes_symbol():
    calls=[]
    r=fetch_mexc_spot_ohlcv(symbol="btcusdt",timeframe="1m",start_time_ms=BASE,
        end_time_ms=BASE+120_000,as_of_ms=BASE+120_000,
        transport=lambda u,p,t:(calls.append((u,p,t)) or [row(BASE),row(BASE+60_000)]))
    assert r.request is not None and r.provider=="mexc" and r.market_type=="spot"
    assert r.symbol=="BTCUSDT" and r.timeframe=="1m"
    assert [c.open_time_ms for c in r.request.candles]==[BASE,BASE+60_000]
    assert calls[0][0].endswith("/api/v3/klines")

def test_mexc_pagination_advances_from_last_open_time():
    calls=[]
    def transport(u,p,t):
        calls.append(dict(p))
        return [row(BASE),row(BASE+60_000)] if len(calls)==1 else [row(BASE+120_000)]
    r=call(limit=2,end_time_ms=BASE+180_000,as_of_ms=BASE+180_000,transport=transport)
    assert r.request is not None and r.pages==2 and r.accepted_rows==3
    assert calls[1]["startTime"]==BASE+60_001

def test_mexc_cutoff_excludes_open_and_future_candles():
    r=call(as_of_ms=BASE+30_000,transport=lambda *_:[row(BASE)])
    assert r.request is None and r.errors==("NO_USABLE_CLOSED_CANDLES",)

def test_mexc_normalizes_exclusive_close_time_to_inclusive_millisecond():
    r=call(transport=lambda *_:[row(BASE)])
    assert r.request is not None and r.request.candles[0].close_time_ms==BASE+59_999
    assert any("MEXC_EXCLUSIVE_CLOSE_TIME_NORMALIZED" in w for w in r.warnings)

def test_mexc_keeps_already_inclusive_provider_close_time():
    r=call(transport=lambda *_:[row(BASE,BASE+59_999)])
    assert r.request is not None and r.request.candles[0].close_time_ms==BASE+59_999

def test_mexc_malformed_rows_are_isolated_and_counted():
    r=call(transport=lambda *_:[["bad"],row(BASE)])
    assert r.request is not None and r.received_rows==2 and r.accepted_rows==1
    assert any("MEXC_ROW_MALFORMED" in w for w in r.warnings)

def test_mexc_non_list_response_is_rejected():
    r=call(transport=lambda *_:{"code":-1,"msg":"error"})
    assert r.request is None and r.errors==("MEXC_RESPONSE_SHAPE_INVALID",)

def test_mexc_http_429_retries_with_retry_after():
    calls=[]; delays=[]
    def transport(*_):
        calls.append(1)
        if len(calls)==1: raise MEXCProviderError("limited",status_code=429,retry_after="1.25")
        return [row(BASE)]
    r=call(transport=transport,sleep=delays.append)
    assert r.request is not None and len(calls)==2 and delays==[1.25]

def test_mexc_http_418_is_not_retried():
    calls=[]
    def transport(*_):
        calls.append(1); raise MEXCProviderError("banned",status_code=418)
    r=call(transport=transport,sleep=lambda _:None)
    assert r.request is None and len(calls)==1 and r.errors==("banned",)

def test_mexc_server_error_retries():
    calls=[]
    def transport(*_):
        calls.append(1)
        if len(calls)==1: raise MEXCProviderError("server",status_code=503)
        return [row(BASE)]
    r=call(transport=transport,sleep=lambda _:None)
    assert r.request is not None and len(calls)==2

def test_mexc_network_retries_are_bounded():
    calls=[]
    def transport(*_):
        calls.append(1); raise MEXCProviderError("offline")
    r=call(transport=transport,max_retries=1,sleep=lambda _:None)
    assert r.request is None and len(calls)==2 and r.errors==("offline",)

def test_mexc_rejects_unsupported_and_calendar_month_intervals():
    a=call(timeframe="2m")
    b=call(timeframe="1M")
    assert a.errors==("MEXC_INTERVAL_UNSUPPORTED",)
    assert b.errors==("MEXC_INTERVAL_UNSUPPORTED",)

def test_mexc_rejects_invalid_time_window_and_limit():
    a=call(end_time_ms=BASE-1)
    b=call(limit=1001)
    assert a.errors==("TIME_WINDOW_INVALID",)
    assert b.errors==("REQUEST_LIMITS_INVALID",)

def test_mexc_rejects_non_finite_timing():
    import math
    r=call(timeout=math.inf)
    assert r.errors==("REQUEST_LIMITS_INVALID",)

def test_mexc_rejects_fractional_open_timestamp():
    r=call(transport=lambda *_:[[f"{BASE}.5","10","12","9","11","100",BASE+59_999,"1000"]])
    assert r.request is None and r.errors==("MEXC_PAGE_HAS_NO_VALID_OPEN_TIMES",)

def test_mexc_transport_timeout_is_reported():
    import technical_brain.adapters.mexc as adapter
    original=adapter.urlopen
    adapter.urlopen=lambda *a,**k:(_ for _ in ()).throw(TimeoutError("timeout"))
    try:
        r=fetch_mexc_spot_ohlcv(symbol="BTCUSDT",timeframe="1m",start_time_ms=BASE,
            end_time_ms=BASE+60_000,as_of_ms=BASE+60_000,max_retries=0)
    finally: adapter.urlopen=original
    assert r.request is None and "MEXC_NETWORK_ERROR:TimeoutError" in r.errors[0]

def test_mexc_cursor_stall_is_detected():
    calls=[]
    def transport(u,p,t):
        calls.append(dict(p)); return [row(BASE),row(BASE)]
    r=call(limit=2,transport=transport)
    assert r.request is None and r.errors==("MEXC_PAGINATION_CURSOR_DID_NOT_ADVANCE",)
    assert len(calls)==2
