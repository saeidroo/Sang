import math

from backend.learning.storm_genesis_market_structure import analyze_market_structure

NOW = 1_800_000_000_000
INSTRUMENT = {"venue":"binance","symbol":"BTCUSDT","instrument_type":"spot","base_asset":"BTC","quote_asset":"USDT"}


def identity_key(instrument=INSTRUMENT):
    return "|".join((
        instrument["venue"].lower(), instrument["symbol"].upper(),
        instrument["instrument_type"].lower(), instrument["base_asset"].upper(),
        instrument["quote_asset"].upper(), instrument.get("settlement_asset", "").upper(),
        instrument.get("contract_id", ""),
    ))


IDENTITY_KEY = identity_key()


def book(ts=NOW-1000, instrument=INSTRUMENT):
    return {"timestamp_ms":ts,"instrument_identity_key":identity_key(instrument),
            "bids":[[99.0,2.0],[98.0,3.0]],"asks":[[101.0,1.0],[102.0,4.0]]}


def test_market_structure_computes_spread_depth_imbalance_and_microprice():
    out=analyze_market_structure(INSTRUMENT,book(),[
        {"trade_id":"trade-1","price":100,"size":2,"side":"buy","timestamp_ms":NOW-500},
        {"trade_id":"trade-2","price":100,"size":1,"side":"sell","timestamp_ms":NOW-300}],
        trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW)
    assert out["status"]=="ok"
    assert out["instrument"]["instrument_type"]=="spot"
    assert out["orderbook"]["spread_bps"]>0
    assert out["orderbook"]["bid_depth_quote"]>0 and out["orderbook"]["ask_depth_quote"]>0
    assert out["orderbook"]["depth_imbalance"] is not None
    assert out["orderbook"]["microprice"]>0
    assert out["trade_flow"]["taker_imbalance"]>0
    assert out["score"] is None and out["score_contribution"] is None
    assert out["entry_ready"] is False and out["real_orders_enabled"] is False


def test_spot_and_derivative_identity_are_not_collapsed():
    derivative={**INSTRUMENT,"instrument_type":"linear_perpetual","settlement_asset":"USDT"}
    a=analyze_market_structure(derivative,book(instrument=derivative),[],observed_at_ms=NOW)
    b=analyze_market_structure(INSTRUMENT,book(),[],observed_at_ms=NOW)
    assert a["instrument"]["identity_key"]!=b["instrument"]["identity_key"]


def test_missing_settlement_currency_rejects_derivative_identity():
    derivative={**INSTRUMENT,"instrument_type":"linear_perpetual"}
    out=analyze_market_structure(derivative,book(),[],observed_at_ms=NOW)
    assert out["status"]=="invalid_instrument"
    assert out["reason"]=="derivative_settlement_asset_missing"


def test_stale_or_future_orderbook_never_becomes_valid():
    stale=analyze_market_structure(INSTRUMENT,book(NOW-20_000),[],observed_at_ms=NOW)
    future=analyze_market_structure(INSTRUMENT,book(NOW+10_000),[],observed_at_ms=NOW)
    assert stale["orderbook"]["status"]=="stale"
    assert future["orderbook"]["status"]=="future_timestamp"
    assert stale["entry_ready"] is False and future["entry_ready"] is False


def test_crossed_book_is_rejected_and_trades_remain_separate():
    crossed={"timestamp_ms":NOW-100,"instrument_identity_key":IDENTITY_KEY,"bids":[[102,1]],"asks":[[101,1]]}
    trades=[{"price":100,"size":1,"side":"buy","timestamp_ms":NOW-100}]
    out=analyze_market_structure(INSTRUMENT,crossed,trades,trade_instrument_identity_key=IDENTITY_KEY,observed_at_ms=NOW)
    assert out["orderbook"]["status"]=="locked_or_crossed_book"
    assert out["trade_flow"]["valid_trade_count"]==1
    assert out["status"]=="partial"


def test_invalid_stale_and_future_trades_are_counted_not_imputed():
    trades=[
        {"price":100,"size":1,"side":"buy","timestamp_ms":NOW-500_000},
        {"price":100,"size":1,"side":"sell","timestamp_ms":NOW+10_000},
        {"price":100,"size":1,"side":"unknown","timestamp_ms":NOW-100}]
    out=analyze_market_structure(INSTRUMENT,book(),trades,trade_instrument_identity_key=IDENTITY_KEY,observed_at_ms=NOW)
    assert out["trade_flow"]["valid_trade_count"]==0
    assert out["trade_flow"]["ignored"]=={"invalid":1,"stale":1,"future":1,"numeric_overflow":0,"identity_missing":0,"instrument_mismatch":0,"duplicate_trade_id":0,"conflicting_duplicate_trade_id":0,"missing_trade_id":3}
    assert out["trade_flow"]["taker_imbalance"] is None


def test_trade_rows_without_stable_ids_are_partial_not_complete():
    trades = [
        {"price": 100, "size": 2, "side": "buy", "timestamp_ms": NOW - 500},
        {"price": 100, "size": 1, "side": "sell", "timestamp_ms": NOW - 300},
    ]
    out = analyze_market_structure(
        INSTRUMENT, book(), trades,
        trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW,
    )
    assert out["trade_flow"]["valid_trade_count"] == 2
    assert out["trade_flow"]["ignored"]["missing_trade_id"] == 2
    assert out["trade_flow"]["status"] == "partial"
    assert out["status"] == "partial"


def test_invalid_numeric_levels_do_not_contaminate_depth():
    dirty={"timestamp_ms":NOW-100,"instrument_identity_key":IDENTITY_KEY,
           "bids":[[99,1],[float("nan"),2],[98,-1]],"asks":[[101,1],[102,0]]}
    out=analyze_market_structure(INSTRUMENT,dirty,[],observed_at_ms=NOW)
    assert out["orderbook"]["status"]=="invalid_levels"
    assert out["orderbook"]["rejected_bid_levels"]==2
    assert out["orderbook"]["rejected_ask_levels"]==1
    assert "spread_bps" not in out["orderbook"]
    assert out["orderbook"]["observed"] is False


def test_dated_futures_keep_expiry_contracts_separate():
    near={**INSTRUMENT,"instrument_type":"dated_future","settlement_asset":"USDT","contract_id":"BTCUSDT-20261225"}
    far={**INSTRUMENT,"instrument_type":"dated_future","settlement_asset":"USDT","contract_id":"BTCUSDT-20270326"}
    a=analyze_market_structure(near,book(instrument=near),[],observed_at_ms=NOW)
    b=analyze_market_structure(far,book(instrument=far),[],observed_at_ms=NOW)
    assert a["instrument"]["identity_key"]!=b["instrument"]["identity_key"]


def test_dated_future_requires_explicit_contract_identity():
    dated={**INSTRUMENT,"instrument_type":"dated_future","settlement_asset":"USDT"}
    out=analyze_market_structure(dated,book(),[],observed_at_ms=NOW)
    assert out["status"]=="invalid_instrument"
    assert out["reason"]=="dated_future_contract_id_missing"


def test_small_future_skew_is_still_rejected_as_future_data():
    future_book = book(NOW + 1_000)
    out = analyze_market_structure(INSTRUMENT, future_book, [
        {"price": 100, "size": 1, "side": "buy", "timestamp_ms": NOW + 1_000}
    ], trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW)
    assert out["orderbook"]["status"] == "future_timestamp"
    assert out["trade_flow"]["ignored"]["future"] == 1
    assert out["entry_ready"] is False
    assert out["real_orders_enabled"] is False



def test_market_structure_rejects_fractional_and_boolean_timestamps():
    fractional_book = {**book(), "timestamp_ms": NOW - 1000.5}
    out = analyze_market_structure(INSTRUMENT, fractional_book, [], observed_at_ms=NOW)
    assert out["orderbook"]["status"] == "timestamp_missing_or_invalid"
    fractional_trade = {"price": 100, "size": 1, "side": "buy", "timestamp_ms": NOW - 1.5}
    out = analyze_market_structure(INSTRUMENT, book(), [fractional_trade], trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW)
    assert out["trade_flow"]["valid_trade_count"] == 0
    assert out["trade_flow"]["ignored"]["invalid"] == 1
    boolean_book = {**book(), "timestamp_ms": True}
    out = analyze_market_structure(INSTRUMENT, boolean_book, [], observed_at_ms=NOW)
    assert out["orderbook"]["status"] == "timestamp_missing_or_invalid"


def test_market_structure_rejects_fractional_or_boolean_time_limits():
    for kwargs in (
        {"observed_at_ms": NOW + 0.5},
        {"max_book_age_ms": 5000.5},
        {"max_trade_age_ms": True},
        {"depth_levels": 2.5},
    ):
        args = {"observed_at_ms": NOW}
        args.update(kwargs)
        out = analyze_market_structure(INSTRUMENT, book(), [], **args)
        assert out["status"] == "invalid_request"



def test_market_structure_rejects_boolean_prices_and_sizes():
    bad_book = {"timestamp_ms": NOW - 1000, "instrument_identity_key": IDENTITY_KEY,
                "bids": [[True, 2]], "asks": [[101, 1]]}
    out = analyze_market_structure(INSTRUMENT, bad_book, [], observed_at_ms=NOW)
    assert out["orderbook"]["status"] == "invalid_levels"
    bad_trade = {"price": True, "size": 1, "side": "buy", "timestamp_ms": NOW - 1}
    out = analyze_market_structure(INSTRUMENT, book(), [bad_trade], trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW)
    assert out["trade_flow"]["valid_trade_count"] == 0
    assert out["trade_flow"]["ignored"]["invalid"] == 1



def test_market_structure_never_emits_infinite_depth_or_trade_totals():
    huge_book = {
        "timestamp_ms": NOW - 1000, "instrument_identity_key": IDENTITY_KEY,
        "bids": [[99, 1e306], [98, 1e306]],
        "asks": [[101, 1]],
    }
    huge_trades = [
        {"price": 100, "size": 1e306, "side": "buy", "timestamp_ms": NOW - 2},
        {"price": 100, "size": 1e306, "side": "buy", "timestamp_ms": NOW - 1},
    ]
    out = analyze_market_structure(INSTRUMENT, huge_book, huge_trades, trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW)
    assert out["status"] == "partial"
    assert out["orderbook"]["depth_status"] == "numeric_overflow"
    assert out["orderbook"]["bid_depth_quote"] is None
    assert out["orderbook"]["depth_imbalance"] is None
    assert out["trade_flow"]["status"] == "numeric_overflow"
    assert out["trade_flow"]["total_quote_notional"] is None
    for section in (out["orderbook"], out["trade_flow"]):
        for value in section.values():
            if isinstance(value, float):
                assert math.isfinite(value)


def test_market_structure_uses_stable_mid_and_microprice_calculation():
    book_data = {
        "timestamp_ms": NOW - 1000, "instrument_identity_key": IDENTITY_KEY,
        "bids": [[1e308, 1e-308]],
        "asks": [[1.1e308, 1e-308]],
    }
    out = analyze_market_structure(INSTRUMENT, book_data, [], observed_at_ms=NOW)
    assert out["orderbook"]["status"] == "available"
    assert math.isfinite(out["orderbook"]["mid_price"])
    assert math.isfinite(out["orderbook"]["microprice"])



def test_market_structure_rejects_missing_or_mismatched_orderbook_identity():
    missing = book()
    missing.pop("instrument_identity_key")
    out = analyze_market_structure(INSTRUMENT, missing, [], observed_at_ms=NOW)
    assert out["orderbook"]["status"] == "instrument_identity_missing"
    mismatched = book()
    mismatched["instrument_identity_key"] = "coinbase|BTCUSDT|spot|BTC|USDT||"
    out = analyze_market_structure(INSTRUMENT, mismatched, [], observed_at_ms=NOW)
    assert out["orderbook"]["status"] == "instrument_identity_mismatch"
    assert "spread_bps" not in out["orderbook"]
    assert out["orderbook"]["observed"] is False


def test_market_structure_requires_matching_identity_for_trade_batch():
    trades = [{"price": 100, "size": 1, "side": "buy", "timestamp_ms": NOW - 1}]
    missing = analyze_market_structure(INSTRUMENT, book(), trades, observed_at_ms=NOW)
    assert missing["trade_flow"]["valid_trade_count"] == 0
    assert missing["trade_flow"]["ignored"]["identity_missing"] == 1
    mismatch = analyze_market_structure(
        INSTRUMENT, book(), trades, trade_instrument_identity_key="coinbase|BTCUSDT|spot|BTC|USDT||",
        observed_at_ms=NOW,
    )
    assert mismatch["trade_flow"]["valid_trade_count"] == 0
    assert mismatch["trade_flow"]["ignored"]["instrument_mismatch"] == 1
    accepted = analyze_market_structure(
        INSTRUMENT, book(), trades, trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW,
    )
    assert accepted["trade_flow"]["valid_trade_count"] == 1



def test_market_structure_rejects_non_string_instrument_identity_fields():
    for field, value in (
        ("venue", True), ("symbol", 123), ("instrument_type", ["spot"]),
        ("base_asset", {"asset": "BTC"}), ("quote_asset", False),
        ("settlement_asset", 123), ("contract_id", True),
    ):
        candidate = {**INSTRUMENT, field: value}
        out = analyze_market_structure(candidate, book(), [], observed_at_ms=NOW)
        assert out["status"] == "invalid_instrument"
        assert out["reason"] == "instrument_identity_fields_must_be_valid_strings"



def test_linear_perpetual_quote_notional_uses_explicit_base_multiplier():
    linear = {
        **INSTRUMENT, "instrument_type": "linear_perpetual",
        "settlement_asset": "USDT", "quantity_unit": "contracts",
        "contract_multiplier_base": 1e-200,
    }
    identity = identity_key(linear)
    raw_book = {
        "timestamp_ms": NOW - 100, "instrument_identity_key": identity,
        "bids": [[1e200, 1e200]], "asks": [[1.1e200, 1e200]],
    }
    trades = [{"trade_id": "l1", "price": 1e200, "size": 1e200,
               "side": "buy", "timestamp_ms": NOW - 1}]
    out = analyze_market_structure(
        linear, raw_book, trades, trade_instrument_identity_key=identity,
        observed_at_ms=NOW,
    )
    assert out["orderbook"]["depth_status"] == "available"
    assert out["orderbook"]["bid_depth_quote"] == 1e200
    assert out["trade_flow"]["status"] == "available"
    assert out["trade_flow"]["total_quote_notional"] == 1e200


def test_inverse_contract_quote_notional_uses_fixed_quote_contract_value():
    inverse = {
        **INSTRUMENT, "instrument_type": "inverse_perpetual",
        "settlement_asset": "BTC", "quantity_unit": "contracts",
        "contract_value_quote": 100.0,
    }
    identity = identity_key(inverse)
    raw_book = {
        "timestamp_ms": NOW - 100, "instrument_identity_key": identity,
        "bids": [[100, 2]], "asks": [[101, 3]],
    }
    trades = [{"trade_id": "i1", "price": 100, "size": 4,
               "side": "sell", "timestamp_ms": NOW - 1}]
    out = analyze_market_structure(
        inverse, raw_book, trades, trade_instrument_identity_key=identity,
        observed_at_ms=NOW,
    )
    assert out["orderbook"]["bid_depth_quote"] == 200.0
    assert out["trade_flow"]["total_quote_notional"] == 400.0


def test_derivative_without_quantity_contract_spec_withholds_quote_notional():
    derivative = {
        **INSTRUMENT, "instrument_type": "linear_perpetual",
        "settlement_asset": "USDT", "quantity_unit": "contracts",
    }
    identity = identity_key(derivative)
    raw_book = {
        "timestamp_ms": NOW - 100, "instrument_identity_key": identity,
        "bids": [[99, 2]], "asks": [[101, 3]],
    }
    trades = [{"price": 100, "size": 2, "side": "buy", "timestamp_ms": NOW - 1}]
    out = analyze_market_structure(
        derivative, raw_book, trades, trade_instrument_identity_key=identity,
        observed_at_ms=NOW,
    )
    assert out["orderbook"]["status"] == "available"
    assert out["orderbook"]["depth_status"] == "contract_multiplier_missing"
    assert out["orderbook"]["bid_depth_quote"] is None
    assert out["trade_flow"]["status"] == "contract_multiplier_missing"
    assert out["trade_flow"]["valid_trade_count"] == 1
    assert out["trade_flow"]["total_quote_notional"] is None
    assert out["status"] == "partial"
    assert out["score"] is None


def test_market_structure_deduplicates_identical_trade_ids_and_rejects_conflicts():
    trades = [
        {"trade_id": "same-1", "price": 100, "size": 1, "side": "buy", "timestamp_ms": NOW - 2},
        {"trade_id": "same-1", "price": 100, "size": 1, "side": "buy", "timestamp_ms": NOW - 2},
    ]
    accepted = analyze_market_structure(
        INSTRUMENT, book(), trades, trade_instrument_identity_key=IDENTITY_KEY,
        observed_at_ms=NOW,
    )
    assert accepted["trade_flow"]["valid_trade_count"] == 1
    assert accepted["trade_flow"]["ignored"]["duplicate_trade_id"] == 1
    assert accepted["trade_flow"]["buy_quote_notional"] == 100

    conflicting = [trades[0], {**trades[1], "price": 101}]
    rejected = analyze_market_structure(
        INSTRUMENT, book(), conflicting, trade_instrument_identity_key=IDENTITY_KEY,
        observed_at_ms=NOW,
    )
    assert rejected["trade_flow"]["valid_trade_count"] == 0
    assert rejected["trade_flow"]["status"] == "invalid_data"
    assert rejected["trade_flow"]["ignored"]["conflicting_duplicate_trade_id"] == 2


def test_market_structure_rejects_duplicate_trade_id_with_conflicting_instrument_identity():
    foreign = identity_key({
        **INSTRUMENT, "symbol": "ETHUSDT", "base_asset": "ETH",
    })
    trades = [
        {"trade_id": "same-id", "instrument_identity_key": IDENTITY_KEY,
         "price": 100, "size": 1, "side": "buy", "timestamp_ms": NOW - 2},
        {"trade_id": "same-id", "instrument_identity_key": foreign,
         "price": 100, "size": 1, "side": "buy", "timestamp_ms": NOW - 2},
    ]
    out = analyze_market_structure(
        INSTRUMENT, book(), trades,
        trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW,
    )
    assert out["trade_flow"]["valid_trade_count"] == 0
    assert out["trade_flow"]["status"] == "invalid_data"
    assert out["trade_flow"]["ignored"]["conflicting_duplicate_trade_id"] == 2


def test_market_structure_distinguishes_empty_trade_batch_from_unsupplied():
    absent = analyze_market_structure(INSTRUMENT, book(), None, observed_at_ms=NOW)
    empty = analyze_market_structure(INSTRUMENT, book(), [], observed_at_ms=NOW)
    assert absent["trade_flow"]["status"] == "not_supplied"
    assert empty["trade_flow"]["status"] == "insufficient_data"
    assert absent["status"] == "ok"
    assert empty["status"] == "partial"


def test_market_structure_classifies_all_stale_or_future_trade_batches():
    stale = analyze_market_structure(
        INSTRUMENT, book(), [{"price": 100, "size": 1, "side": "buy",
                              "timestamp_ms": NOW - 500_000}],
        trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW,
    )
    future = analyze_market_structure(
        INSTRUMENT, book(), [{"price": 100, "size": 1, "side": "buy",
                              "timestamp_ms": NOW + 1}],
        trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW,
    )
    assert stale["trade_flow"]["status"] == "stale"
    assert future["trade_flow"]["status"] == "future_timestamp"



def test_derivative_quantity_unit_base_rejects_ignored_contract_multiplier():
    derivative = {
        **INSTRUMENT, "instrument_type": "linear_perpetual",
        "settlement_asset": "USDT", "quantity_unit": "base",
        "contract_multiplier_base": 0.001,
    }
    out = analyze_market_structure(derivative, book(), None, observed_at_ms=NOW)
    assert out["status"] == "invalid_instrument"
    assert out["reason"] == "contract_multiplier_conflicts_with_base_quantity"


def test_unknown_derivative_depth_is_not_reported_as_one_sided_book():
    derivative = {
        **INSTRUMENT, "instrument_type": "linear_perpetual",
        "settlement_asset": "USDT", "quantity_unit": "contracts",
    }
    identity = identity_key(derivative)
    raw_book = {
        "timestamp_ms": NOW - 100, "instrument_identity_key": identity,
        "bids": [[99, 2]], "asks": [[101, 3]],
    }
    out = analyze_market_structure(
        derivative, raw_book, None, observed_at_ms=NOW,
    )
    assert out["orderbook"]["status"] == "available"
    assert out["orderbook"]["depth_status"] == "contract_multiplier_missing"
    assert out["orderbook"]["single_side_depth"] is None
    assert out["orderbook"]["size_imbalance"] is not None
    assert out["orderbook"]["spread_bps"] is not None


def test_spot_orderbook_reports_individual_depth_level_coverage():
    raw = {
        "timestamp_ms": NOW - 100, "instrument_identity_key": IDENTITY_KEY,
        "bids": [[99, 1], [98, 1], [97, 1]],
        "asks": [[101, 1]],
    }
    out = analyze_market_structure(INSTRUMENT, raw, None, observed_at_ms=NOW, depth_levels=3)
    assert out["orderbook"]["depth_levels_requested"] == 3
    assert out["orderbook"]["bid_depth_levels_used"] == 3
    assert out["orderbook"]["ask_depth_levels_used"] == 1
    assert out["orderbook"]["depth_levels_used"] == 1

def test_duplicate_orderbook_price_levels_are_rejected_not_summed():
    for side in ("bids", "asks"):
        malformed = book()
        malformed[side] = [[99.0, 2.0], [99.0, 3.0]]
        out = analyze_market_structure(
            INSTRUMENT, malformed, [], observed_at_ms=NOW,
        )
        assert out["orderbook"]["status"] == "invalid_levels"
        assert out["orderbook"]["rejected_bid_levels" if side == "bids"
                  else "rejected_ask_levels"] == 1
        assert out["orderbook"].get("bid_depth_quote") is None
        assert out["orderbook"].get("ask_depth_quote") is None
        assert out["status"] == "partial"

def test_market_structure_rejects_per_row_instrument_identity_mismatch():
    foreign_identity = "binance|ETHUSDT|spot|ETH|USDT||"
    trades = [
        {
            "trade_id": "btc-1", "instrument_identity_key": IDENTITY_KEY,
            "price": 100, "size": 1, "side": "buy", "timestamp_ms": NOW - 2,
        },
        {
            "trade_id": "eth-1", "instrument_identity_key": foreign_identity,
            "price": 2000, "size": 5, "side": "buy", "timestamp_ms": NOW - 1,
        },
        {
            "trade_id": "bad-identity", "instrument_identity_key": "",
            "price": 100, "size": 1, "side": "sell", "timestamp_ms": NOW - 1,
        },
    ]
    out = analyze_market_structure(
        INSTRUMENT, book(), trades,
        trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW,
    )
    assert out["trade_flow"]["valid_trade_count"] == 1
    assert out["trade_flow"]["buy_quote_notional"] == 100
    assert out["trade_flow"]["sell_quote_notional"] == 0
    assert out["trade_flow"]["ignored"]["instrument_mismatch"] == 1
    assert out["trade_flow"]["ignored"]["identity_missing"] == 1
    assert out["trade_flow"]["status"] == "partial"
    assert out["status"] == "partial"

def test_market_structure_classifies_fully_foreign_trade_batch_as_mismatch():
    foreign_trades = [
        {
            "trade_id": "eth-1", "instrument_identity_key": "binance|ETHUSDT|spot|ETH|USDT||",
            "price": 2000, "size": 1, "side": "buy", "timestamp_ms": NOW - 1,
        },
        {
            "trade_id": "eth-2", "instrument_identity_key": "binance|ETHUSDT|spot|ETH|USDT||",
            "price": 2001, "size": 1, "side": "sell", "timestamp_ms": NOW - 2,
        },
    ]
    out = analyze_market_structure(
        INSTRUMENT, book(), foreign_trades,
        trade_instrument_identity_key=IDENTITY_KEY, observed_at_ms=NOW,
    )
    assert out["trade_flow"]["valid_trade_count"] == 0
    assert out["trade_flow"]["status"] == "instrument_mismatch"
    assert out["trade_flow"]["ignored"]["instrument_mismatch"] == 2
    assert out["trade_flow"]["buy_quote_notional"] is None
    assert out["status"] == "partial"

