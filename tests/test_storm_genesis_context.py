from backend.learning.storm_genesis_context import (
    analyze_derivatives_context,
    analyze_market_breadth,
    analyze_order_flow,
    analyze_volatility_regime,
    build_support_resistance_zones,
    run_context,
)

NOW = 1_800_000_000_000


def bars(n=100):
    rows = []
    price = 100.0
    for i in range(n):
        op = price
        close = op * (1.001 if i % 3 else 0.999)
        rows.append({
            "open_time_ms": NOW - (n-i) * 60_000,
            "close_time_ms": NOW - (n-i-1) * 60_000,
            "open": op, "high": max(op, close) * 1.002,
            "low": min(op, close) * 0.998, "close": close,
            "volume": 100 + i,
        })
        price = close
    return rows


def test_volatility_requires_sufficient_history():
    out = analyze_volatility_regime(bars(5), observed_at_ms=NOW)
    assert out["status"] == "insufficient_data"
    assert out["score"] is None


def test_volatility_is_descriptive_and_has_no_direction():
    out = analyze_volatility_regime(bars(), observed_at_ms=NOW)
    assert out["status"] in ("available", "insufficient_history")
    assert out["atr"] > 0
    assert out["directional_implication"] == "none"
    assert out["score"] is None


def test_volatility_excludes_future_bars():
    future = bars(100) + [{**bars(1)[0], "close_time_ms": NOW + 1}]
    out = analyze_volatility_regime(future, observed_at_ms=NOW)
    assert out["sample_size"] == 100


def test_volatility_rejects_invalid_parameters():
    out = analyze_volatility_regime(bars(), observed_at_ms=NOW, atr_period=0)
    assert out["status"] == "invalid_request"


def test_zones_require_confirmed_structure():
    out = build_support_resistance_zones(bars(5), observed_at_ms=NOW)
    assert out["status"] == "insufficient_data"
    assert out["zones"] == []


def test_zones_do_not_claim_stop_locations():
    out = build_support_resistance_zones(bars(), observed_at_ms=NOW)
    assert out["stop_locations_observed"] is False
    assert out["score"] is None


def test_zones_reject_future_bars():
    data = bars()
    data.append({**data[-1], "close_time_ms": NOW + 1000})
    out = build_support_resistance_zones(data, observed_at_ms=NOW)
    assert out["status"] in ("available", "insufficient_structure")


def test_zones_reject_invalid_tolerance():
    out = build_support_resistance_zones(bars(), observed_at_ms=NOW, tolerance_pct=1)
    assert out["status"] == "invalid_request"


def test_order_flow_uses_explicit_aggressor_side():
    trades = [
        {"timestamp_ms": NOW-1000, "price": 10, "quantity": 2, "aggressor_side": "buy", "sequence": 1},
        {"timestamp_ms": NOW-900, "price": 10, "quantity": 1, "aggressor_side": "sell", "sequence": 2},
    ]
    out = analyze_order_flow(trades, None, observed_at_ms=NOW)
    assert out["buy_notional"] == 20
    assert out["sell_notional"] == 10
    assert out["delta_notional"] == 10
    assert out["aggressor_side_source"] == "explicit_input_only"


def test_order_flow_does_not_infer_side_from_missing_field():
    trades = [{"timestamp_ms": NOW-1000, "price": 10, "quantity": 2}]
    out = analyze_order_flow(trades, None, observed_at_ms=NOW)
    assert out["trade_count"] == 0
    assert out["status"] == "insufficient_data"


def test_order_flow_accepts_array_orderbook_levels():
    book = {"timestamp_ms": NOW-1000, "bids": [[99, 3]], "asks": [[101, 1]]}
    out = analyze_order_flow([], book, observed_at_ms=NOW)
    assert out["book"]["status"] == "available"
    assert out["book"]["imbalance"] == 0.5


def test_order_flow_rejects_stale_orderbook():
    book = {"timestamp_ms": NOW-100_000, "bids": [[99, 3]], "asks": [[101, 1]]}
    out = analyze_order_flow([], book, observed_at_ms=NOW, max_age_ms=1000)
    assert out["book"]["status"] == "unavailable"


def test_order_flow_rejects_future_trade():
    trades = [{"timestamp_ms": NOW+1, "price": 10, "quantity": 2, "aggressor_side": "buy"}]
    out = analyze_order_flow(trades, None, observed_at_ms=NOW)
    assert out["trade_count"] == 0


def test_derivatives_preserve_units_and_no_oi_direction():
    out = analyze_derivatives_context(
        [{"timestamp_ms": NOW-1000, "rate": 0.0001, "unit": "fraction_per_8h"}],
        [{"timestamp_ms": NOW-1000, "value": 1200, "unit": "contracts"}],
        [], observed_at_ms=NOW,
    )
    assert out["status"] == "available"
    assert out["funding"]["unit"] == "fraction_per_8h"
    assert out["open_interest"]["unit"] == "contracts"
    assert out["open_interest_direction"] == "not_inferable_from_oi_alone"


def test_derivatives_exclude_future_observations():
    out = analyze_derivatives_context(
        [{"timestamp_ms": NOW+1, "rate": 0.1, "unit": "fraction"}],
        [], [], observed_at_ms=NOW,
    )
    assert out["status"] == "insufficient_data"


def test_derivatives_do_not_assume_funding_is_policy_rate():
    out = analyze_derivatives_context([], [], [], observed_at_ms=NOW)
    assert out["funding_is_policy_rate"] is False


def test_breadth_requires_point_in_time_listed_universe():
    assets = [
        {"timestamp_ms": NOW, "symbol": "BTC", "return_pct": 1, "is_listed": True, "market_cap": 100},
        {"timestamp_ms": NOW, "symbol": "ALT", "return_pct": 2, "is_listed": True, "market_cap": 50},
        {"timestamp_ms": NOW, "symbol": "DELISTED", "return_pct": 5, "is_listed": False, "market_cap": 10},
    ]
    out = analyze_market_breadth(assets, observed_at_ms=NOW)
    assert out["asset_count"] == 2
    assert out["advancers"] == 2
    assert out["btc_dominance_pct"] == (100/150)*100
    assert out["universe_is_point_in_time"] is True


def test_breadth_excludes_future_availability():
    assets = [
        {"timestamp_ms": NOW, "available_at_ms": NOW+1, "symbol": "BTC", "return_pct": 1, "is_listed": True},
        {"timestamp_ms": NOW, "symbol": "ALT", "return_pct": -1, "is_listed": True},
    ]
    out = analyze_market_breadth(assets, observed_at_ms=NOW)
    assert out["status"] == "insufficient_universe"


def test_breadth_does_not_mix_snapshot_timestamps():
    assets = [
        {"timestamp_ms": NOW, "symbol": "BTC", "return_pct": 1, "is_listed": True},
        {"timestamp_ms": NOW-1000, "symbol": "ALT", "return_pct": -1, "is_listed": True},
    ]
    out = analyze_market_breadth(assets, observed_at_ms=NOW)
    assert out["asset_count"] == 1
    assert out["status"] == "insufficient_universe"


def test_breadth_returns_none_for_dominance_without_all_market_caps():
    assets = [
        {"timestamp_ms": NOW, "symbol": "BTC", "return_pct": 1, "is_listed": True, "market_cap": 100},
        {"timestamp_ms": NOW, "symbol": "ALT", "return_pct": -1, "is_listed": True},
    ]
    out = analyze_market_breadth(assets, observed_at_ms=NOW)
    assert out["btc_dominance_pct"] is None


def test_context_runner_is_shadow_only_and_does_not_score():
    out = run_context({"observed_at_ms": NOW, "bars": bars()})
    assert out["status"] == "shadow_only"
    assert out["read_only"] is True
    assert out["radar_mutation"] is False
    assert out["real_orders_enabled"] is False
    assert out["score_1_to_10"] is None
    assert out["verdict"] == "NOT_EVALUATED"


def test_context_runner_rejects_missing_observation_time():
    out = run_context({"bars": bars()})
    assert out["status"] == "invalid_request"
