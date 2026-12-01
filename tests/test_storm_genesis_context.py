from backend.learning.storm_genesis_context import (
    analyze_derivatives_context,
    analyze_market_breadth,
    analyze_order_flow,
    analyze_cryptostruct_native_archive,
    replay_cryptostruct_orderbook_events,
    analyze_crypto_lob_stream_archive,
    replay_orderbook_diffs,
    analyze_volatility_regime,
    build_support_resistance_zones,
    _cluster_price_pivots,
    run_context,
)

NOW = 1_800_000_000_000



DEFAULT_ORDER_FLOW_CONTEXT = {
    "venue": "BINANCE",
    "instrument_id": "BTCUSDT",
    "quote_currency": "USDT",
    "quantity_unit": "BTC",
    "price_basis": "quote_per_quantity_unit",
    "contract_multiplier": 1,
    "sequence_scope_id": "BINANCE:BTCUSDT:trades:session-1",
}


def _analyze_order_flow(trades, orderbook, **kwargs):
    context = {**DEFAULT_ORDER_FLOW_CONTEXT}
    if kwargs.get("expected_instrument_id") is not None:
        context["instrument_id"] = kwargs["expected_instrument_id"]
    def enrich(row):
        if not isinstance(row, dict):
            return row
        return {**context, "sequence_scope_id": context.get("sequence_scope_id"), **row}
    if isinstance(trades, (list, tuple)):
        trades = [enrich(row) for row in trades]
    elif isinstance(trades, dict):
        trades = enrich(trades)
    if isinstance(orderbook, dict):
        orderbook = enrich(orderbook)
    kwargs.setdefault("expected_market_context", context)
    kwargs.setdefault("expected_instrument_id", context["instrument_id"])
    return analyze_order_flow(trades, orderbook, **kwargs)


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
    out = analyze_volatility_regime(bars(5), observed_at_ms=NOW, expected_interval_ms=60_000)
    assert out["status"] == "insufficient_data"
    assert out["score"] is None


def test_volatility_is_descriptive_and_has_no_direction():
    out = analyze_volatility_regime(bars(), observed_at_ms=NOW, expected_interval_ms=60_000)
    assert out["status"] in ("available", "insufficient_history")
    assert out["atr"] > 0
    assert out["directional_implication"] == "none"
    assert out["score"] is None


def test_volatility_excludes_future_bars():
    future = bars(100) + [{**bars(1)[0], "close_time_ms": NOW + 1}]
    out = analyze_volatility_regime(future, observed_at_ms=NOW, expected_interval_ms=60_000)
    assert out["sample_size"] == 100


def test_volatility_rejects_invalid_parameters():
    out = analyze_volatility_regime(bars(), observed_at_ms=NOW, atr_period=0)
    assert out["status"] == "invalid_request"


def test_volatility_requires_explicit_expected_interval():
    out = analyze_volatility_regime(bars(), observed_at_ms=NOW)
    assert out["status"] == "invalid_request"
    assert out["regime"] == "unknown"
    assert out["score"] is None


def test_zones_require_confirmed_structure():
    out = build_support_resistance_zones(bars(5), observed_at_ms=NOW, expected_interval_ms=60_000)
    assert out["status"] == "insufficient_data"
    assert out["zones"] == []


def test_zones_do_not_claim_stop_locations():
    out = build_support_resistance_zones(bars(), observed_at_ms=NOW, expected_interval_ms=60_000)
    assert out["stop_locations_observed"] is False
    assert out["score"] is None


def test_zones_reject_future_bars():
    data = bars()
    data.append({**data[-1], "close_time_ms": NOW + 1000})
    out = build_support_resistance_zones(data, observed_at_ms=NOW, expected_interval_ms=60_000)
    assert out["status"] in ("available", "insufficient_structure")


def test_zones_reject_invalid_tolerance():
    out = build_support_resistance_zones(bars(), observed_at_ms=NOW, tolerance_pct=1)
    assert out["status"] == "invalid_request"


def test_order_flow_uses_explicit_aggressor_side():
    trades = [
        {"timestamp_ms": NOW-1000, "price": 10, "quantity": 2, "aggressor_side": "buy", "sequence": 1},
        {"timestamp_ms": NOW-900, "price": 10, "quantity": 1, "aggressor_side": "sell", "sequence": 2},
    ]
    out = _analyze_order_flow(trades, None, observed_at_ms=NOW)
    assert out["buy_notional"] == 20
    assert out["sell_notional"] == 10
    assert out["delta_notional"] == 10
    assert out["aggressor_side_source"] == "explicit_input_only"


def test_order_flow_does_not_infer_side_from_missing_field():
    trades = [{"timestamp_ms": NOW-1000, "price": 10, "quantity": 2}]
    out = _analyze_order_flow(trades, None, observed_at_ms=NOW)
    assert out["trade_count"] == 0
    assert out["status"] == "insufficient_data"


def test_order_flow_accepts_array_orderbook_levels():
    book = {"timestamp_ms": NOW-1000, "bids": [[99, 3]], "asks": [[101, 1]]}
    out = _analyze_order_flow([], book, observed_at_ms=NOW)
    assert out["book"]["status"] == "available"
    assert out["book"]["imbalance"] == 0.5


def test_order_flow_rejects_stale_orderbook():
    book = {"timestamp_ms": NOW-100_000, "bids": [[99, 3]], "asks": [[101, 1]]}
    out = _analyze_order_flow([], book, observed_at_ms=NOW, max_age_ms=1000)
    assert out["book"]["status"] == "stale"


def test_order_flow_rejects_future_trade():
    trades = [{"timestamp_ms": NOW+1, "price": 10, "quantity": 2, "aggressor_side": "buy"}]
    out = _analyze_order_flow(trades, None, observed_at_ms=NOW)
    assert out["trade_count"] == 0


def test_derivatives_preserve_units_and_no_oi_direction():
    out = analyze_derivatives_context(
        [{"timestamp_ms": NOW-1000, "rate": 0.0001, "unit": "fraction_per_8h"}],
        [{"timestamp_ms": NOW-1000, "value": 1200, "unit": "contracts"}],
        [], observed_at_ms=NOW,
    )
    assert out["status"] == "partial"
    assert out["instrument_identity_checked"] is False
    assert out["instrument_identity_unverified"] is True
    assert out["market_context_status"] == "unverified"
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
    assert out["btc_dominance_pct"] is None
    assert out["status"] == "partial"
    assert out["universe_complete"] is False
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
    assert out["lessons"]["6"]["status"] == "invalid_request"
    assert out["lessons"]["6"]["score"] is None
    assert out["lessons"]["7"]["status"] == "invalid_request"
    assert out["lessons"]["7"]["score"] is None


def test_context_runner_passes_explicit_interval_to_lesson6():
    out = run_context({
        "observed_at_ms": NOW, "bars": bars(), "expected_interval_ms": 60_000,
    })
    lesson6 = out["lessons"]["6"]
    assert lesson6["status"] in ("available", "insufficient_history")
    assert lesson6["expected_interval_ms"] == 60_000
    assert lesson6["quality"]["interval_spacing_verified"] is True
    assert lesson6["score"] is None
    lesson7 = out["lessons"]["7"]
    assert lesson7["status"] in ("available", "insufficient_structure")
    assert lesson7["quality"]["interval_spacing_verified"] is True
    assert lesson7["score"] is None
    assert lesson7["stop_locations_observed"] is False


def test_context_runner_rejects_missing_observation_time():
    out = run_context({"bars": bars()})
    assert out["status"] == "invalid_request"


def _universe_metadata(count, timestamp=NOW):
    return {
        "is_complete": True,
        "expected_member_count": count,
        "snapshot_timestamp_ms": timestamp,
        "available_at_ms": NOW,
        "universe_id": "test-universe-v1",
        "source": "unit-test-provider",
    }


def _breadth_assets():
    return [
        {"timestamp_ms": NOW, "available_at_ms": NOW, "symbol": "BTC",
         "return_pct": 1.0, "is_listed": True, "market_cap": 100.0},
        {"timestamp_ms": NOW, "available_at_ms": NOW, "symbol": "ALT",
         "return_pct": -1.0, "is_listed": True, "market_cap": 50.0},
        {"timestamp_ms": NOW, "available_at_ms": NOW, "symbol": "FLAT",
         "return_pct": 0.0, "is_listed": True, "market_cap": 25.0},
    ]


def test_volatility_rejects_boolean_and_fractional_parameters():
    assert analyze_volatility_regime(
        bars(), observed_at_ms=NOW, atr_period=True
    )["status"] == "invalid_request"
    assert analyze_volatility_regime(
        bars(), observed_at_ms=NOW, history_period=14.5
    )["status"] == "invalid_request"


def test_volatility_rejects_duplicate_and_unsorted_close_timestamps():
    data = bars(30)
    duplicate = [dict(row) for row in data]
    duplicate[10]["close_time_ms"] = duplicate[9]["close_time_ms"]
    assert analyze_volatility_regime(
        duplicate, observed_at_ms=NOW, expected_interval_ms=60_000
    )["status"] == "invalid_data"

    unsorted = [dict(row) for row in data]
    unsorted[10], unsorted[11] = unsorted[11], unsorted[10]
    assert analyze_volatility_regime(
        unsorted, observed_at_ms=NOW, expected_interval_ms=60_000
    )["status"] == "invalid_data"


def test_volatility_checks_explicit_interval_spacing():
    data = bars(30)
    assert analyze_volatility_regime(
        data, observed_at_ms=NOW, expected_interval_ms=60_000
    )["quality"]["interval_spacing_verified"] is True
    broken = [dict(row) for row in data]
    broken[15]["close_time_ms"] += 1
    assert analyze_volatility_regime(
        broken, observed_at_ms=NOW, expected_interval_ms=60_000
    )["status"] == "invalid_data"


def test_volatility_reports_exact_simple_atr_and_unannualized_rv():
    data = []
    for i in range(3):
        data.append({
            "close_time_ms": NOW - (2-i) * 60_000,
            "open": 100.0, "high": 102.0, "low": 98.0, "close": 100.0,
        })
    out = analyze_volatility_regime(
        data, observed_at_ms=NOW, atr_period=2, history_period=2,
        expected_interval_ms=60_000,
    )
    assert out["atr"] == 4.0
    assert out["atr_pct"] == 0.04
    assert out["realized_volatility"] == 0.0
    assert out["realized_volatility_annualized"] is False
    assert out["atr_method"] == "simple_moving_average_true_range"
    assert out["score"] is None


def test_volatility_does_not_silently_drop_invalid_closed_candles():
    data = bars(30)
    data[12] = {**data[12], "high": data[12]["low"] - 1}
    out = analyze_volatility_regime(data, observed_at_ms=NOW, expected_interval_ms=60_000)
    assert out["status"] == "invalid_data"
    assert out["quality"]["rejected"]["invalid_ohlc"] == 1


def test_volatility_reference_quantiles_use_only_prior_observations():
    import math

    original = bars(100)
    first = analyze_volatility_regime(
        original, observed_at_ms=NOW, expected_interval_ms=60_000
    )
    changed = [dict(row) for row in original]
    changed[-1]["high"] = max(
        changed[-1]["high"], changed[-1]["open"], changed[-1]["close"]
    ) * 1.8
    second = analyze_volatility_regime(
        changed, observed_at_ms=NOW, expected_interval_ms=60_000
    )

    assert first["status"] == second["status"] == "available"
    assert first["rolling_reference_count"] == 60
    assert second["rolling_reference_count"] == 60
    assert math.isclose(first["regime_q25"], second["regime_q25"], rel_tol=0, abs_tol=1e-15)
    assert math.isclose(first["regime_q75"], second["regime_q75"], rel_tol=0, abs_tol=1e-15)
    assert first["atr"] != second["atr"]
    assert first["score"] is second["score"] is None
    assert first["directional_implication"] == second["directional_implication"] == "none"


def test_volatility_requires_ten_prior_reference_observations():
    insufficient = analyze_volatility_regime(
        bars(12), observed_at_ms=NOW, atr_period=2, history_period=20,
        expected_interval_ms=60_000,
    )
    sufficient = analyze_volatility_regime(
        bars(13), observed_at_ms=NOW, atr_period=2, history_period=20,
        expected_interval_ms=60_000,
    )
    assert insufficient["status"] == "insufficient_history"
    assert insufficient["rolling_reference_count"] == 9
    assert insufficient["regime"] == "unknown"
    assert sufficient["status"] == "available"
    assert sufficient["rolling_reference_count"] == 10


def _volatility_bars_from_widths(widths):
    count = len(widths)
    return [
        {
            "close_time_ms": NOW - (count - index - 1) * 60_000,
            "open": 100.0,
            "high": 100.0 + width / 2.0,
            "low": 100.0 - width / 2.0,
            "close": 100.0,
        }
        for index, width in enumerate(widths)
    ]


def test_volatility_classifies_low_normal_and_high_against_prior_distribution():
    cases = [
        ([8.0] * 10 + [0.5, 0.5, 0.5], "low"),
        ([float(i) for i in range(1, 11)] + [6.0, 6.0, 6.0], "normal"),
        ([1.0] * 12 + [10.0], "high"),
    ]
    for widths, expected_regime in cases:
        out = analyze_volatility_regime(
            _volatility_bars_from_widths(widths),
            observed_at_ms=NOW,
            atr_period=2,
            history_period=20,
            expected_interval_ms=60_000,
        )
        assert out["status"] == "available", out
        assert out["regime"] == expected_regime, out
        assert out["rolling_reference_count"] == 10
        assert out["score"] is None
        assert out["directional_implication"] == "none"


def test_volatility_true_range_includes_up_and_down_gaps():
    import math

    data = [
        {"close_time_ms": NOW - 120_000, "open": 100.0,
         "high": 101.0, "low": 99.0, "close": 100.0},
        {"close_time_ms": NOW - 60_000, "open": 108.0,
         "high": 110.0, "low": 108.0, "close": 109.0},
        {"close_time_ms": NOW, "open": 102.0,
         "high": 105.0, "low": 100.0, "close": 101.0},
    ]
    out = analyze_volatility_regime(
        data, observed_at_ms=NOW, atr_period=2, history_period=2,
        expected_interval_ms=60_000,
    )
    assert out["atr"] == 9.5
    assert math.isclose(out["atr_pct"], 9.5 / 101.0, rel_tol=1e-12)
    expected_rv = __import__("statistics").stdev([
        math.log(109.0) - math.log(100.0),
        math.log(101.0) - math.log(109.0),
    ])
    assert math.isclose(out["realized_volatility"], expected_rv, rel_tol=1e-12)
    assert out["regime"] == "unknown"
    assert out["score"] is None


def _pivot_bars():
    highs = [11, 15, 12, 13, 11, 16, 12, 13, 11]
    lows = [9, 9, 9, 9, 8, 9, 9, 9, 8]
    result = []
    for i, (high, low) in enumerate(zip(highs, lows)):
        result.append({
            "close_time_ms": NOW - (len(highs)-i-1) * 60_000,
            "open": 10.0, "high": float(high), "low": float(low),
            "close": 10.0,
        })
    return result


def test_zone_clusters_never_chain_beyond_total_tolerance_width():
    pivots = [
        {"price": 100.0, "pivot_at_ms": 1},
        {"price": 100.2, "pivot_at_ms": 2},
        {"price": 100.4, "pivot_at_ms": 3},
    ]
    clusters = _cluster_price_pivots(pivots, 0.003)
    assert [len(cluster) for cluster in clusters] == [2, 1]
    for cluster in clusters:
        prices = [item["price"] for item in cluster]
        midpoint = (min(prices) + max(prices)) / 2.0
        assert (max(prices) - min(prices)) / midpoint <= 0.003


def test_zone_clustering_is_deterministic_for_input_permutations():
    pivots = [
        {"price": 100.0, "pivot_at_ms": 1},
        {"price": 100.2, "pivot_at_ms": 2},
        {"price": 100.4, "pivot_at_ms": 3},
        {"price": 101.0, "pivot_at_ms": 4},
    ]
    first = _cluster_price_pivots(pivots, 0.003)
    second = _cluster_price_pivots(list(reversed(pivots)), 0.003)
    assert [[x["pivot_at_ms"] for x in group] for group in first] == [
        [x["pivot_at_ms"] for x in group] for group in second
    ]


def test_zones_publish_pivot_confirmation_time_not_pivot_time():
    out = build_support_resistance_zones(
        _pivot_bars(), observed_at_ms=NOW, left_bars=1, right_bars=1,
        expected_interval_ms=60_000
    )
    assert out["status"] == "available"
    resistance = [zone for zone in out["zones"] if zone["kind"] == "resistance"]
    assert resistance
    assert all(zone["last_confirmed_at_ms"] > max(zone["pivot_times_ms"])
               for zone in resistance)


def test_zones_reject_duplicate_timestamps_instead_of_replacing_rows():
    data = _pivot_bars()
    data[4]["close_time_ms"] = data[3]["close_time_ms"]
    out = build_support_resistance_zones(data, observed_at_ms=NOW, left_bars=1, right_bars=1, expected_interval_ms=60_000)
    assert out["status"] == "invalid_data"
    assert out["zones"] == []


def test_zones_reject_boolean_window_parameters():
    out = build_support_resistance_zones(
        _pivot_bars(), observed_at_ms=NOW, left_bars=True
    )
    assert out["status"] == "invalid_request"


def test_zones_require_exact_interval_when_requested():
    data = _pivot_bars()
    out = build_support_resistance_zones(
        data, observed_at_ms=NOW, left_bars=1, right_bars=1,
        expected_interval_ms=60_000,
    )
    assert out["quality"]["interval_spacing_verified"] is True
    broken = [dict(row) for row in data]
    broken[4]["close_time_ms"] += 1
    assert build_support_resistance_zones(
        broken, observed_at_ms=NOW, left_bars=1, right_bars=1,
        expected_interval_ms=60_000,
    )["status"] == "invalid_data"



def test_zones_flag_only_the_documented_failed_upside_break():
    data = _pivot_bars()
    data[-1].update({"high": 17.0, "low": 9.0, "close": 10.0})
    out = build_support_resistance_zones(
        data, observed_at_ms=NOW, left_bars=1, right_bars=1,
        expected_interval_ms=60_000,
    )
    assert any(
        item["type"] == "possible_failed_upside_break"
        for item in out["possible_sweeps"]
    )
    assert out["stop_locations_observed"] is False
    assert out["score"] is None


def test_zones_flag_only_the_documented_failed_downside_break():
    data = _pivot_bars()
    data[-1].update({"high": 11.0, "low": 7.0, "close": 10.0})
    out = build_support_resistance_zones(
        data, observed_at_ms=NOW, left_bars=1, right_bars=1,
        expected_interval_ms=60_000,
    )
    assert any(
        item["type"] == "possible_failed_downside_break"
        for item in out["possible_sweeps"]
    )
    assert out["stop_locations_observed"] is False
    assert out["score"] is None


def test_zones_require_expected_interval_and_fail_closed_when_missing():
    out = build_support_resistance_zones(_pivot_bars(), observed_at_ms=NOW)
    assert out["status"] == "invalid_request"
    assert out["zones"] == []
    assert out["score"] is None


def test_zones_reject_gaps_even_when_timestamps_are_increasing():
    data = _pivot_bars()
    data[4]["close_time_ms"] += 1
    out = build_support_resistance_zones(
        data, observed_at_ms=NOW, left_bars=1, right_bars=1,
        expected_interval_ms=60_000,
    )
    assert out["status"] == "invalid_data"
    assert out["zones"] == []


def test_order_flow_excludes_stale_trades():
    trades = [{
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
        "aggressor_side": "buy",
    }]
    out = _analyze_order_flow(trades, None, observed_at_ms=NOW, max_age_ms=100)
    assert out["trade_count"] == 0
    assert out["rejected"]["stale"] == 1
    assert out["status"] == "insufficient_data"


def test_order_flow_deduplicates_identical_trade_ids():
    trade = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
        "aggressor_side": "buy", "trade_id": "t-1",
    }
    out = _analyze_order_flow([trade, dict(trade)], None, observed_at_ms=NOW)
    assert out["trade_count"] == 1
    assert out["buy_notional"] == 20
    assert out["rejected"]["duplicate"] == 1


def test_order_flow_excludes_all_conflicting_copies_of_trade_id():
    first = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
        "aggressor_side": "buy", "trade_id": "same-id",
    }
    second = {**first, "quantity": 3}
    out = _analyze_order_flow([first, second], None, observed_at_ms=NOW)
    assert out["trade_count"] == 0
    assert out["conflicting_trade_ids_excluded"] == 1
    assert out["status"] == "insufficient_data"


def test_order_flow_counts_missing_sequence_numbers():
    trades = [
        {"timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
         "aggressor_side": "buy", "sequence": 100},
        {"timestamp_ms": NOW-900, "price": 10, "quantity": 1,
         "aggressor_side": "sell", "sequence": 102},
    ]
    out = _analyze_order_flow(trades, None, observed_at_ms=NOW)
    assert out["sequence_gap_count"] == 1


def test_order_flow_aggregates_all_book_levels_after_sorting():
    book = {
        "timestamp_ms": NOW-1000,
        "bids": [[98, 1], [99, 2]],
        "asks": [[103, 1], [101, 3]],
    }
    out = _analyze_order_flow([], book, observed_at_ms=NOW)
    assert out["book"]["status"] == "available"
    assert out["book"]["best_bid"] == 99
    assert out["book"]["best_ask"] == 101
    assert out["book"]["bid_depth_quantity"] == 3
    assert out["book"]["ask_depth_quantity"] == 4
    assert out["book"]["bid_level_count"] == 2
    assert out["book"]["ask_level_count"] == 2


def test_order_flow_rejects_entire_book_when_any_level_is_invalid():
    book = {
        "timestamp_ms": NOW-1000,
        "bids": [[99, 2], [98, -1]],
        "asks": [[101, 1]],
    }
    out = _analyze_order_flow([], book, observed_at_ms=NOW)
    assert out["book"]["status"] == "invalid_levels"
    assert out["book"]["imbalance"] is None


def test_order_flow_rejects_crossed_or_duplicate_price_levels():
    crossed = {
        "timestamp_ms": NOW-1000, "bids": [[102, 1]], "asks": [[101, 1]]
    }
    duplicate = {
        "timestamp_ms": NOW-1000, "bids": [[99, 1], [99, 2]], "asks": [[101, 1]]
    }
    assert _analyze_order_flow([], crossed, observed_at_ms=NOW)["book"]["status"] == "crossed_or_locked_book"
    assert _analyze_order_flow([], duplicate, observed_at_ms=NOW)["book"]["status"] == "duplicate_price_levels"


def test_order_flow_checks_orderbook_instrument_identity():
    book = {
        "timestamp_ms": NOW-1000, "instrument_id": "ETH-USD",
        "bids": [[99, 1]], "asks": [[101, 1]],
    }
    out = _analyze_order_flow(
        [], book, observed_at_ms=NOW, expected_instrument_id="BTC-USD"
    )
    assert out["book"]["status"] == "instrument_mismatch"


def test_order_flow_rejects_boolean_and_fractional_times():
    trades = [
        {"timestamp_ms": True, "price": 10, "quantity": 1, "aggressor_side": "buy"},
        {"timestamp_ms": NOW-500.5, "price": 10, "quantity": 1, "aggressor_side": "buy"},
    ]
    out = _analyze_order_flow(trades, None, observed_at_ms=NOW)
    assert out["trade_count"] == 0
    assert out["rejected"]["invalid"] == 2


def test_derivatives_calculates_open_interest_change_only_with_matching_units():
    out = analyze_derivatives_context(
        [],
        [
            {"timestamp_ms": NOW-3000, "value": 100, "unit": "contracts"},
            {"timestamp_ms": NOW-1000, "value": 125, "unit": "contracts"},
        ],
        [], observed_at_ms=NOW,
    )
    assert out["open_interest"]["change"] == 25
    assert out["open_interest"]["change_pct"] == 25
    assert out["open_interest"]["history_points"] == 2
    assert out["open_interest_direction"] == "not_inferable_from_oi_alone"


def test_derivatives_never_calculates_change_across_different_units():
    out = analyze_derivatives_context(
        [],
        [
            {"timestamp_ms": NOW-3000, "value": 100, "unit": "contracts"},
            {"timestamp_ms": NOW-1000, "value": 200, "unit": "USD"},
        ],
        [], observed_at_ms=NOW,
    )
    assert out["open_interest"]["unit"] == "USD"
    assert out["open_interest"]["change"] is None
    assert out["open_interest"]["history_points"] == 1


def test_derivatives_deduplicates_exact_liquidation_event_ids():
    event = {
        "timestamp_ms": NOW-1000, "quantity": 2, "unit": "contracts",
        "side": "long", "liquidation_id": "liq-1",
    }
    out = analyze_derivatives_context([], [], [event, dict(event)], observed_at_ms=NOW)
    assert len(out["liquidations"]) == 1
    assert out["rejected"]["duplicate"] == 1
    assert out["liquidation_totals"][0]["quantity"] == 2


def test_derivatives_excludes_conflicting_liquidation_event_ids():
    event = {
        "timestamp_ms": NOW-1000, "quantity": 2, "unit": "contracts",
        "side": "long", "liquidation_id": "liq-same",
    }
    out = analyze_derivatives_context(
        [], [], [event, {**event, "quantity": 3}], observed_at_ms=NOW
    )
    assert out["liquidations"] == []
    assert out["conflicting_liquidation_ids_excluded"] == 1


def test_derivatives_rejects_negative_open_interest_and_invalid_liquidation_side():
    out = analyze_derivatives_context(
        [], [{"timestamp_ms": NOW-1000, "value": -10, "unit": "contracts"}],
        [{"timestamp_ms": NOW-1000, "quantity": 1, "unit": "contracts", "side": "unknown-side"}],
        observed_at_ms=NOW,
    )
    assert out["open_interest"] is None
    assert out["liquidations"] == []
    assert out["rejected"]["invalid"] == 2


def test_derivatives_checks_instrument_identity_for_all_inputs():
    funding = [{"timestamp_ms": NOW-1000, "rate": 0.001, "unit": "fraction",
                "instrument_id": "ETH-PERP"}]
    out = analyze_derivatives_context(
        funding, [], [], observed_at_ms=NOW, expected_instrument_id="BTC-PERP"
    )
    assert out["funding"] is None
    assert out["rejected"]["instrument_mismatch"] == 1


def test_derivatives_rejects_boolean_observation_time_and_age():
    assert analyze_derivatives_context(
        [], [], [], observed_at_ms=True
    )["status"] == "invalid_request"
    assert analyze_derivatives_context(
        [], [], [], observed_at_ms=NOW, max_age_ms=True
    )["status"] == "invalid_request"


def test_breadth_computes_dominance_only_with_verified_complete_universe_metadata():
    assets = _breadth_assets()
    out = analyze_market_breadth(
        assets, observed_at_ms=NOW,
        universe_metadata=_universe_metadata(len(assets)),
    )
    assert out["status"] == "available"
    assert out["universe_complete"] is True
    assert out["btc_dominance_pct"] == (100/175)*100
    assert out["universe_metadata_validation"] == "structural_only_not_provider_authentication"


def test_breadth_missing_universe_provenance_keeps_dominance_unknown():
    out = analyze_market_breadth(_breadth_assets(), observed_at_ms=NOW)
    assert out["status"] == "partial"
    assert out["btc_dominance_pct"] is None
    assert out["universe_complete"] is False


def test_breadth_rejects_duplicate_symbols_in_one_snapshot():
    assets = _breadth_assets()
    assets.append({**assets[1], "return_pct": 4})
    out = analyze_market_breadth(
        assets, observed_at_ms=NOW,
        universe_metadata=_universe_metadata(len(assets)),
    )
    assert out["status"] == "invalid_data"
    assert out["duplicate_symbol_count"] == 1
    assert out["btc_dominance_pct"] is None


def test_breadth_requires_metadata_count_to_match_snapshot_size():
    assets = _breadth_assets()
    out = analyze_market_breadth(
        assets, observed_at_ms=NOW,
        universe_metadata=_universe_metadata(len(assets)+1),
    )
    assert out["status"] == "partial"
    assert out["btc_dominance_pct"] is None


def test_breadth_rejects_future_availability_from_complete_universe_claim():
    assets = _breadth_assets()
    assets[1] = {**assets[1], "available_at_ms": NOW+1}
    out = analyze_market_breadth(
        assets, observed_at_ms=NOW,
        universe_metadata=_universe_metadata(len(assets)),
    )
    assert out["status"] == "partial"
    assert out["asset_count"] == 2
    assert out["universe_complete"] is False
    assert out["btc_dominance_pct"] is None


def test_breadth_handles_missing_btc_and_no_decliners_without_inventing_ratios():
    assets = [
        {"timestamp_ms": NOW, "available_at_ms": NOW, "symbol": "AAA",
         "return_pct": 1, "is_listed": True, "market_cap": 20},
        {"timestamp_ms": NOW, "available_at_ms": NOW, "symbol": "BBB",
         "return_pct": 2, "is_listed": True, "market_cap": 30},
    ]
    out = analyze_market_breadth(
        assets, observed_at_ms=NOW,
        universe_metadata=_universe_metadata(2),
    )
    assert out["status"] == "available"
    assert out["btc_return_pct"] is None
    assert out["relative_breadth_vs_btc_pct"] is None
    assert out["advance_decline_ratio"] is None
    assert out["btc_dominance_pct"] is None


def test_breadth_rejects_boolean_and_fractional_timestamps():
    assets = [
        {"timestamp_ms": True, "symbol": "BTC", "return_pct": 1, "is_listed": True},
        {"timestamp_ms": NOW-1.5, "symbol": "ALT", "return_pct": -1, "is_listed": True},
    ]
    out = analyze_market_breadth(assets, observed_at_ms=NOW)
    assert out["status"] == "insufficient_universe"
    assert out["asset_count"] == 0


def test_runner_protects_all_radar_fields_and_keeps_final_score_null():
    out = run_context({
        "observed_at_ms": NOW, "bars": bars(),
        "candidate_membership": ["A", "B"], "candidate_order": ["B", "A"],
        "candidate_rank": {"A": 1, "B": 2},
    })
    assert out["status"] == "shadow_only"
    assert out["read_only"] is True
    assert out["real_orders_enabled"] is False
    assert out["radar_mutation"] is False
    assert out["candidate_membership_mutation"] is False
    assert out["candidate_order_mutation"] is False
    assert out["candidate_rank_mutation"] is False
    assert out["score_1_to_10"] is None
    assert out["verdict"] == "NOT_EVALUATED"
    assert all(lesson["score"] is None for lesson in out["lessons"].values())


def test_order_flow_uses_equal_level_counts_for_depth_imbalance():
    book = {
        "timestamp_ms": NOW-1000,
        "bids": [[99, 1], [98, 9], [97, 90]],
        "asks": [[101, 1]],
    }
    out = _analyze_order_flow([], book, observed_at_ms=NOW)
    parsed = out["book"]
    assert parsed["status"] == "available"
    assert parsed["depth_level_count"] == 1
    assert parsed["bid_depth_quantity"] == 1
    assert parsed["ask_depth_quantity"] == 1
    assert parsed["imbalance"] == 0
    assert parsed["bid_available_depth_quantity"] == 100
    assert parsed["ask_available_depth_quantity"] == 1
    assert parsed["imbalance_method"] == "matched_top_n_levels"


def test_order_flow_invalid_sequence_does_not_poison_valid_duplicate_id():
    invalid = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
        "aggressor_side": "buy", "trade_id": "same", "sequence": "not-an-int",
    }
    valid = {**invalid, "sequence": 7}
    out = _analyze_order_flow([invalid, valid], None, observed_at_ms=NOW)
    assert out["trade_count"] == 1
    assert out["buy_notional"] == 20
    assert out["rejected"]["invalid"] == 1
    assert out["rejected"]["duplicate"] == 0


def test_order_flow_rejects_negative_sequence_numbers():
    trade = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
        "aggressor_side": "buy", "sequence": -1,
    }
    out = _analyze_order_flow([trade], None, observed_at_ms=NOW)
    assert out["trade_count"] == 0
    assert out["rejected"]["invalid"] == 1
    assert out["sequence_gap_count"] is None


def test_order_flow_reports_malformed_trade_rows_and_partial_status():
    valid = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
        "aggressor_side": "buy",
    }
    out = _analyze_order_flow([valid, ["not", "a", "trade"]], None, observed_at_ms=NOW)
    assert out["trade_count"] == 1
    assert out["rejected"]["invalid"] == 1
    assert out["status"] == "partial"


def test_order_flow_marks_supplied_invalid_book_as_partial_with_valid_trades():
    trade = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
        "aggressor_side": "buy",
    }
    invalid_book = {
        "timestamp_ms": NOW-1000,
        "bids": [[102, 1]], "asks": [[101, 1]],
    }
    out = _analyze_order_flow([trade], invalid_book, observed_at_ms=NOW)
    assert out["trade_count"] == 1
    assert out["book"]["status"] == "crossed_or_locked_book"
    assert out["status"] == "partial"


def test_order_flow_conflicted_trade_ids_do_not_pollute_sequence_gaps():
    first = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
        "aggressor_side": "buy", "trade_id": "conflict", "sequence": 1,
    }
    conflict = {**first, "quantity": 2, "sequence": 3}
    retained = {
        "timestamp_ms": NOW-800, "price": 10, "quantity": 1,
        "aggressor_side": "sell", "trade_id": "retained", "sequence": 5,
    }
    out = _analyze_order_flow([first, conflict, retained], None, observed_at_ms=NOW)
    assert out["trade_count"] == 1
    assert out["conflicting_trade_ids_excluded"] == 1
    assert out["sequence_gap_count"] == 0


def test_order_flow_rejects_trade_from_wrong_expected_instrument():
    trade = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
        "aggressor_side": "buy", "instrument_id": "ETH-USD",
    }
    out = _analyze_order_flow(
        [trade], None, observed_at_ms=NOW, expected_instrument_id="BTC-USD"
    )
    assert out["trade_count"] == 0
    assert out["rejected"]["instrument_mismatch"] == 1
    assert out["instrument_identity_checked"] is True


def test_order_flow_sequence_gap_counts_missing_sequence_values_not_gap_events():
    trades = [
        {
            "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
            "aggressor_side": "buy", "sequence": 10,
        },
        {
            "timestamp_ms": NOW-900, "price": 10, "quantity": 1,
            "aggressor_side": "sell", "sequence": 15,
        },
    ]
    out = _analyze_order_flow(trades, None, observed_at_ms=NOW)
    assert out["sequence_gap_count"] == 4


def test_order_flow_requires_complete_market_context_before_notional_math():
    trade = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
        "aggressor_side": "buy",
    }
    out = analyze_order_flow([trade], None, observed_at_ms=NOW)
    assert out["status"] == "insufficient_data"
    assert out["buy_notional"] is None
    assert out["market_context_status"] == "missing_or_invalid"


def test_order_flow_applies_contract_multiplier_to_quote_notional():
    trade = {
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
        "aggressor_side": "buy",
    }
    context = {**DEFAULT_ORDER_FLOW_CONTEXT, "contract_multiplier": 0.1}
    enriched = {**context, **trade}
    out = analyze_order_flow(
        [enriched], None, observed_at_ms=NOW,
        expected_market_context=context, expected_instrument_id="BTCUSDT",
    )
    assert out["trade_count"] == 1
    assert out["buy_notional"] == 2
    assert out["notional_unit"] == "USDT"
    assert out["market_context_status"] == "verified"


def test_order_flow_rejects_mixed_venue_quote_unit_and_multiplier():
    rows = []
    for field, bad_value in (
        ("venue", "BYBIT"),
        ("quote_currency", "USD"),
        ("quantity_unit", "CONTRACT"),
        ("price_basis", "inverse_quote_per_contract"),
        ("contract_multiplier", 100),
    ):
        rows.append({
            **DEFAULT_ORDER_FLOW_CONTEXT,
            "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
            "aggressor_side": "buy", field: bad_value,
        })
    out = analyze_order_flow(
        rows, None, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
        expected_instrument_id="BTCUSDT",
    )
    assert out["trade_count"] == 0
    assert out["rejected"]["market_context_mismatch"] == 5
    assert out["buy_notional"] is None
    assert out["status"] == "insufficient_data"


def test_order_flow_rejects_orderbook_with_mismatched_market_context():
    book = {
        **DEFAULT_ORDER_FLOW_CONTEXT, "venue": "BYBIT",
        "timestamp_ms": NOW-1000, "bids": [[99, 1]], "asks": [[101, 1]],
    }
    out = analyze_order_flow(
        [], book, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
        expected_instrument_id="BTCUSDT",
    )
    assert out["book"]["status"] == "market_context_mismatch"
    assert out["status"] == "insufficient_data"


def test_order_flow_run_context_passes_market_context_without_enabling_side_effects():
    payload = {
        "observed_at_ms": NOW,
        "instrument_id": "BTCUSDT",
        "expected_interval_ms": 60_000,
        "order_flow_market_context": DEFAULT_ORDER_FLOW_CONTEXT,
        "trades": [{
            **DEFAULT_ORDER_FLOW_CONTEXT,
            "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
            "aggressor_side": "buy",
        }],
    }
    out = run_context(payload)
    lesson = out["lessons"]["8"]
    assert out["status"] == "shadow_only"
    assert lesson["buy_notional"] == 20
    assert lesson["market_context_status"] == "verified"
    assert out["real_orders_enabled"] is False
    assert out["radar_mutation"] is False


def test_order_flow_keeps_only_matching_contract_rows_and_marks_partial():
    valid = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
        "aggressor_side": "buy",
    }
    wrong_unit = {
        **DEFAULT_ORDER_FLOW_CONTEXT, "quantity_unit": "CONTRACT",
        "timestamp_ms": NOW-900, "price": 10, "quantity": 100,
        "aggressor_side": "sell",
    }
    out = analyze_order_flow(
        [valid, wrong_unit], None, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
        expected_instrument_id="BTCUSDT",
    )
    assert out["trade_count"] == 1
    assert out["buy_notional"] == 20
    assert out["sell_notional"] == 0
    assert out["rejected"]["market_context_mismatch"] == 1
    assert out["status"] == "partial"


def test_order_flow_rejects_book_snapshot_after_latest_accepted_trade():
    trade = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
        "aggressor_side": "buy",
    }
    book = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-500,
        "bids": [[99, 1]], "asks": [[101, 1]],
    }
    out = analyze_order_flow(
        [trade], book, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
        expected_instrument_id="BTCUSDT",
    )
    assert out["book"]["status"] == "snapshot_after_latest_trade"
    assert out["book"]["imbalance"] is None
    assert out["book_trade_alignment"] == "future_relative_to_latest_trade"
    assert out["status"] == "partial"


def test_order_flow_rejects_stale_snapshot_before_trade_alignment():
    trade = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
        "aggressor_side": "buy",
    }
    book = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-4500,
        "bids": [[99, 1]], "asks": [[101, 1]],
    }
    out = analyze_order_flow(
        [trade], book, observed_at_ms=NOW, max_age_ms=2000,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
        expected_instrument_id="BTCUSDT",
    )
    assert out["book"]["status"] == "stale"
    assert out["book"]["imbalance"] is None
    assert out["book_trade_alignment"] == "not_comparable"


def test_order_flow_accepts_book_snapshot_at_or_before_latest_trade():
    trade = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
        "aggressor_side": "buy",
    }
    book = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-1500,
        "bids": [[99, 1]], "asks": [[101, 1]],
    }
    out = analyze_order_flow(
        [trade], book, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
        expected_instrument_id="BTCUSDT",
    )
    assert out["book"]["status"] == "available"
    assert out["book_trade_alignment"] == "snapshot_at_or_before_latest_trade"
    assert out["book_age_at_latest_trade_ms"] == 500


def test_order_flow_sequence_gaps_require_verified_stream_scope():
    context = {key: value for key, value in DEFAULT_ORDER_FLOW_CONTEXT.items()
               if key != "sequence_scope_id"}
    rows = [
        {**context, "timestamp_ms": NOW-1000, "price": 10, "quantity": 1,
         "aggressor_side": "buy", "sequence": 10},
        {**context, "timestamp_ms": NOW-900, "price": 10, "quantity": 1,
         "aggressor_side": "sell", "sequence": 15},
    ]
    out = analyze_order_flow(
        rows, None, observed_at_ms=NOW,
        expected_market_context=context, expected_instrument_id="BTCUSDT",
    )
    assert out["trade_count"] == 2
    assert out["sequence_gap_count"] is None
    assert out["rejected"]["sequence_scope_unverified"] == 2


def test_order_flow_sequence_time_must_increase_with_sequence_id():
    rows = [
        {**DEFAULT_ORDER_FLOW_CONTEXT, "timestamp_ms": NOW-900,
         "price": 10, "quantity": 1, "aggressor_side": "buy", "sequence": 10},
        {**DEFAULT_ORDER_FLOW_CONTEXT, "timestamp_ms": NOW-1000,
         "price": 10, "quantity": 1, "aggressor_side": "sell", "sequence": 11},
    ]
    out = analyze_order_flow(
        rows, None, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
        expected_instrument_id="BTCUSDT",
    )
    assert out["trade_count"] == 2
    assert out["sequence_time_order_valid"] is False
    assert out["sequence_gap_count"] is None


def test_order_flow_requires_explicit_linear_price_basis_for_notional():
    trade = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
        "aggressor_side": "buy",
    }
    context = {key: value for key, value in DEFAULT_ORDER_FLOW_CONTEXT.items()
               if key != "price_basis"}
    out = analyze_order_flow(
        [trade], None, observed_at_ms=NOW,
        expected_market_context=context, expected_instrument_id="BTCUSDT",
    )
    assert out["status"] == "insufficient_data"
    assert out["buy_notional"] is None
    assert out["market_context_status"] == "missing_or_invalid"


def test_order_flow_rejects_inverse_or_ambiguous_price_basis():
    row = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "price_basis": "inverse_quote_per_contract",
        "timestamp_ms": NOW-1000, "price": 10, "quantity": 2,
        "aggressor_side": "buy",
    }
    out = analyze_order_flow(
        [row], None, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
        expected_instrument_id="BTCUSDT",
    )
    assert out["trade_count"] == 0
    assert out["rejected"]["market_context_mismatch"] == 1
    assert out["buy_notional"] is None


def _l2_snapshot(**overrides):
    return {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-3000,
        "last_update_id": 100,
        "bids": [[99, 5], [98, 3]],
        "asks": [[101, 4], [102, 2]],
        **overrides,
    }


def _l2_diff(first, last, timestamp, side, price, quantity, **overrides):
    return {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "first_update_id": first,
        "last_update_id": last,
        "timestamp_ms": timestamp,
        "side": side,
        "price": price,
        "quantity": quantity,
        **overrides,
    }


def test_l2_replay_applies_sequenced_updates_and_computes_top_of_book_ofi():
    snapshot = _l2_snapshot()
    events = [
        _l2_diff(101, 101, NOW-2000, "bid", 99, 3),
        _l2_diff(101, 101, NOW-2000, "ask", 101, 4),
        _l2_diff(102, 102, NOW-1000, "ask", 101, 2),
        _l2_diff(103, 103, NOW+1000, "bid", 100, 9),
    ]
    out = replay_orderbook_diffs(
        snapshot, events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
    )
    assert out["status"] == "available"
    assert out["sequence_continuity_verified"] is True
    assert out["last_update_id"] == 102
    assert out["events_applied"] == 2
    assert out["diff_rows_applied"] == 3
    assert out["future_rows_excluded"] == 1
    assert out["best_bid"] == 99
    assert out["best_ask"] == 101
    assert out["bid_depth_quantity"] == 6
    assert out["ask_depth_quantity"] == 4
    assert out["ofi_sum"] == 0
    assert out["ofi_event_count"] == 2
    assert out["reduced_quantity_is_not_pure_cancellation"] is True


def test_l2_replay_fails_closed_on_update_sequence_gap():
    events = [_l2_diff(102, 102, NOW-1000, "bid", 99, 4)]
    out = replay_orderbook_diffs(
        _l2_snapshot(), events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
    )
    assert out["status"] == "sequence_gap"
    assert out["expected_update_id"] == 101
    assert out["received_first_update_id"] == 102
    assert out["last_verified_update_id"] == 100
    assert out["ofi_sum"] is None


def test_l2_replay_rejects_event_time_regression_against_sequence_order():
    events = [
        _l2_diff(101, 101, NOW-1000, "bid", 99, 4),
        _l2_diff(102, 102, NOW-2000, "ask", 101, 3),
    ]
    out = replay_orderbook_diffs(
        _l2_snapshot(), events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
    )
    assert out["status"] == "event_time_regression"
    assert out["ofi_sum"] is None


def test_l2_replay_prunes_depth_after_each_update_and_zero_removes_level():
    events = [
        _l2_diff(101, 101, NOW-1000, "bid", 100, 2),
        _l2_diff(102, 102, NOW-900, "ask", 101, 0),
    ]
    out = replay_orderbook_diffs(
        _l2_snapshot(), events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT, max_depth=2,
    )
    assert out["status"] == "available"
    assert out["best_bid"] == 100
    assert out["best_ask"] == 102
    assert out["bid_level_count"] == 2
    assert out["ask_level_count"] == 1
    assert out["last_update_id"] == 102


def test_l2_replay_rejects_cross_market_diff_events():
    events = [_l2_diff(101, 101, NOW-1000, "bid", 99, 4, venue="BYBIT")]
    out = replay_orderbook_diffs(
        _l2_snapshot(), events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
    )
    assert out["status"] == "invalid_event_rows"
    assert out["rejected_rows"] == 1


def test_order_flow_uses_replayed_book_and_reports_ofi():
    trade = {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "timestamp_ms": NOW-1000, "price": 100, "quantity": 1,
        "aggressor_side": "buy",
    }
    events = [_l2_diff(101, 101, NOW-1000, "bid", 99, 6)]
    out = analyze_order_flow(
        [trade], _l2_snapshot(), observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
        expected_instrument_id="BTCUSDT", depth_events=events,
    )
    assert out["status"] == "available"
    assert out["book"]["status"] == "available"
    assert out["book"]["ofi_event_count"] == 1
    assert out["book_trade_alignment"] == "snapshot_at_or_before_latest_trade"


def test_run_context_routes_historical_l2_events_into_shadow_only_lesson8():
    payload = {
        "observed_at_ms": NOW,
        "instrument_id": "BTCUSDT",
        "expected_interval_ms": 60_000,
        "order_flow_market_context": DEFAULT_ORDER_FLOW_CONTEXT,
        "trades": [{
            **DEFAULT_ORDER_FLOW_CONTEXT,
            "timestamp_ms": NOW-1000, "price": 100, "quantity": 1,
            "aggressor_side": "buy",
        }],
        "orderbook": _l2_snapshot(),
        "order_flow_depth_events": [
            _l2_diff(101, 101, NOW-1000, "bid", 99, 6)
        ],
    }
    out = run_context(payload)
    lesson = out["lessons"]["8"]
    assert out["status"] == "shadow_only"
    assert lesson["book"]["status"] == "available"
    assert lesson["book"]["ofi_sum"] == 1
    assert lesson["book"]["sequence_continuity_verified"] is True
    assert out["real_orders_enabled"] is False
    assert out["radar_mutation"] is False


def test_l2_replay_discards_diffs_already_included_by_snapshot_anchor():
    events = [
        _l2_diff(99, 99, NOW-4000, "bid", 99, 1),
        _l2_diff(101, 101, NOW-1000, "bid", 99, 4),
    ]
    out = replay_orderbook_diffs(
        _l2_snapshot(), events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
    )
    assert out["status"] == "available"
    assert out["last_update_id"] == 101
    assert out["events_applied"] == 1
    assert out["best_bid"] == 99


def test_l2_replay_rejects_conflicting_timestamps_inside_one_update_id():
    events = [
        _l2_diff(101, 101, NOW-1000, "bid", 99, 4),
        _l2_diff(101, 101, NOW-900, "ask", 101, 3),
    ]
    out = replay_orderbook_diffs(
        _l2_snapshot(), events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
    )
    assert out["status"] == "invalid_event_rows"
    assert out["rejected_rows"] == 1
    assert out["ofi_sum"] is None


def _archive_snapshot_row(side, price, quantity, *, timestamp=NOW-3000, anchor=100,
                           exchange="binance", asset="BTCUSDT"):
    return {
        "timestamp_ms": timestamp, "last_update_id": anchor,
        "exchange": exchange, "asset": asset,
        "side": side, "price": price, "quantity": quantity,
    }


def _archive_depth_row(first, last, side, price, quantity, *,
                       timestamp=NOW-1000, exchange_ts=None,
                       exchange="binance", asset="BTCUSDT"):
    return {
        "timestamp_ms": timestamp, "exchange_ts": exchange_ts,
        "first_update_id": first, "last_update_id": last,
        "exchange": exchange, "asset": asset,
        "side": side, "price": price, "quantity": quantity,
    }


def _archive_trade_row(trade_id, buyer_maker, *, timestamp=NOW-1000,
                       exchange_ts=None, exchange="binance", asset="BTCUSDT"):
    return {
        "timestamp_ms": timestamp, "exchange_ts": exchange_ts,
        "trade_id": trade_id, "buyer_maker": buyer_maker,
        "price": 100, "quantity": 0.5,
        "exchange": exchange, "asset": asset,
    }


def _archive_market_context():
    return {
        **DEFAULT_ORDER_FLOW_CONTEXT,
        "venue": "BINANCE",
        "instrument_id": "BTCUSDT",
    }


def test_crypto_lob_archive_adapter_maps_native_rows_and_buyer_maker_aggressor():
    snapshots = [
        _archive_snapshot_row("bid", 99, 5),
        _archive_snapshot_row("ask", 101, 4),
    ]
    depths = [
        _archive_depth_row(101, 101, "bid", 99, 6, exchange_ts=NOW-950),
    ]
    trades = [
        _archive_trade_row(1, False, exchange_ts=NOW-980),
        _archive_trade_row(2, True, exchange_ts=NOW-970),
    ]
    out = analyze_crypto_lob_stream_archive(
        snapshots, depths, trades, observed_at_ms=NOW,
        expected_market_context=_archive_market_context(),
    )
    assert out["status"] == "available"
    assert out["buy_notional"] == 50
    assert out["sell_notional"] == 50
    assert out["book"]["ofi_sum"] == 1
    assert out["archive_timestamp_basis"] == "timestamp_ms_local_receive"
    assert out["exchange_ts_used_for_alignment"] is False
    assert out["archive_exchange_ts_present_trade_rows"] == 2


def test_crypto_lob_archive_adapter_rejects_old_timestamp_schema_without_exchange_ts():
    snapshots = [
        _archive_snapshot_row("bid", 99, 5),
        _archive_snapshot_row("ask", 101, 4),
    ]
    depth = [_archive_depth_row(101, 101, "bid", 99, 6)]
    depth[0].pop("exchange_ts")
    out = analyze_crypto_lob_stream_archive(
        snapshots, depth, [], observed_at_ms=NOW,
        expected_market_context=_archive_market_context(),
    )
    assert out["status"] == "unsupported_archive_timestamp_schema"
    assert out["book"]["status"] == "timestamp_schema_unverified"


def test_crypto_lob_archive_adapter_never_mixes_exchange_or_asset_rows():
    snapshots = [
        _archive_snapshot_row("bid", 99, 5),
        _archive_snapshot_row("ask", 101, 4),
    ]
    depths = [_archive_depth_row(101, 101, "bid", 99, 6, exchange="bybit")]
    trades = [_archive_trade_row(1, False, asset="ETHUSDT")]
    out = analyze_crypto_lob_stream_archive(
        snapshots, depths, trades, observed_at_ms=NOW,
        expected_market_context=_archive_market_context(),
    )
    assert out["status"] == "partial"
    assert out["archive_rejected"]["market_mismatch"] == 2


def test_crypto_lob_archive_adapter_selects_latest_snapshot_not_after_observation():
    snapshots = [
        _archive_snapshot_row("bid", 98, 2, timestamp=NOW-4000, anchor=90),
        _archive_snapshot_row("ask", 102, 2, timestamp=NOW-4000, anchor=90),
        _archive_snapshot_row("bid", 99, 5, timestamp=NOW+1000, anchor=110),
        _archive_snapshot_row("ask", 101, 4, timestamp=NOW+1000, anchor=110),
    ]
    depths = [_archive_depth_row(91, 91, "bid", 98, 3, timestamp=NOW-3000)]
    out = analyze_crypto_lob_stream_archive(
        snapshots, depths, [], observed_at_ms=NOW,
        expected_market_context=_archive_market_context(),
    )
    assert out["archive_snapshot_last_update_id"] == 90
    assert out["book"]["last_update_id"] == 91
    assert out["status"] == "available"


def test_run_context_routes_archive_rows_and_remains_shadow_only():
    payload = {
        "observed_at_ms": NOW,
        "instrument_id": "BTCUSDT",
        "expected_interval_ms": 60_000,
        "order_flow_archive": {
            "snapshot_rows": [
                _archive_snapshot_row("bid", 99, 5),
                _archive_snapshot_row("ask", 101, 4),
            ],
            "depth_rows": [
                _archive_depth_row(101, 101, "bid", 99, 6),
            ],
            "trade_rows": [_archive_trade_row(1, False)],
            "market_context": _archive_market_context(),
        },
    }
    out = run_context(payload)
    assert out["status"] == "shadow_only"
    assert out["lessons"]["8"]["archive_adapter"] == "crypto_lob_stream"
    assert out["lessons"]["8"]["buy_notional"] == 50
    assert out["real_orders_enabled"] is False
    assert out["radar_mutation"] is False


def test_l2_replay_uses_update_id_anchor_not_snapshot_receive_timestamp_as_lower_bound():
    # A buffered event may be received before the REST snapshot response is
    # written locally while still carrying an update ID beyond the anchor.
    events = [
        _l2_diff(101, 101, NOW-3500, "bid", 99, 6),
    ]
    out = replay_orderbook_diffs(
        _l2_snapshot(timestamp_ms=NOW-3000), events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
    )
    assert out["status"] == "available"
    assert out["last_update_id"] == 101
    assert out["timestamp_ms"] == NOW-3500
    assert out["bid_levels"][0] == [99.0, 6.0]


def test_l2_replay_rejects_conflicting_first_update_ids_for_same_last_id():
    events = [
        _l2_diff(101, 102, NOW-2000, "bid", 99, 6),
        _l2_diff(100, 102, NOW-2000, "ask", 101, 3),
    ]
    out = replay_orderbook_diffs(
        _l2_snapshot(), events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
    )
    assert out["status"] == "invalid_event_rows"
    assert out["rejected_rows"] == 1
    assert out["ofi_sum"] is None


def test_l2_replay_fails_closed_when_snapshot_depth_window_is_exhausted():
    # One exchange update group deletes both visible bids and inserts a
    # replacement below the original snapshot floor.
    events = [
        _l2_diff(101, 101, NOW-1000, "bid", 99, 0),
        _l2_diff(101, 101, NOW-1000, "bid", 98, 0),
        _l2_diff(101, 101, NOW-1000, "bid", 97, 5),
    ]
    out = replay_orderbook_diffs(
        _l2_snapshot(), events, observed_at_ms=NOW,
        expected_market_context=DEFAULT_ORDER_FLOW_CONTEXT,
    )
    assert out["status"] == "depth_window_exhausted"
    assert out["ofi_sum"] is None
    assert out["snapshot_bid_floor"] == 98


def test_crypto_lob_archive_adapter_rejects_non_sequence_exchange_semantics():
    out = analyze_crypto_lob_stream_archive(
        [_archive_snapshot_row("bid", 99, 5), _archive_snapshot_row("ask", 101, 4)],
        [_archive_depth_row(101, 101, "bid", 99, 6, exchange="kraken", asset="BTC/USD")],
        [], observed_at_ms=NOW,
        expected_market_context={
            **DEFAULT_ORDER_FLOW_CONTEXT, "venue": "KRAKEN", "instrument_id": "BTC/USD",
        },
    )
    assert out["status"] == "unsupported_sequence_semantics"
    assert out["book"]["status"] == "unsupported_sequence_semantics"


def test_crypto_lob_archive_adapter_rejects_non_null_invalid_exchange_timestamp():
    snapshots = [
        _archive_snapshot_row("bid", 99, 5),
        _archive_snapshot_row("ask", 101, 4),
    ]
    depth = [_archive_depth_row(101, 101, "bid", 99, 6, exchange_ts="not-a-timestamp")]
    out = analyze_crypto_lob_stream_archive(
        snapshots, depth, [], observed_at_ms=NOW,
        expected_market_context=_archive_market_context(),
    )
    assert out["archive_rejected"]["invalid_exchange_ts"] == 1
    assert out["status"] == "partial"

def _cs_snapshot(event_id, timestamp_ns=NOW*1_000_000-3_000_000_000,
                 instrument=123456):
    return [
        0, instrument, "0", event_id, timestamp_ns, 0,
        [[0, "99", "5", 1], [0, "98", "3", 1],
         [1, "101", "4", 1], [1, "102", "2", 1]],
        True,
    ]


def _cs_update(prev, event_id, levels, timestamp_ns=NOW*1_000_000-1_000_000_000,
               instrument=123456, exchange_timestamp_ns=0):
    return [1, instrument, prev, event_id, timestamp_ns,
            exchange_timestamp_ns, levels]


def _cs_trade_message(event_id, fills, timestamp_ns=NOW*1_000_000-900_000_000,
                     instrument=123456, exchange_timestamp_ns=0):
    return [2, instrument, "trade-prev", event_id, timestamp_ns,
            exchange_timestamp_ns, fills]


def test_cryptostruct_event_chain_replays_opaque_ids_and_atomic_batches():
    events = [
        _cs_snapshot("opaque-snapshot"),
        _cs_update("opaque-snapshot", "hash-1",
                   [[0, "99", "6", 1], [1, "101", "4", 1]]),
        _cs_update("hash-1", "hash-2", [[1, "101", "2", 1]]),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    assert out["status"] == "available"
    assert out["event_chain_verified"] is True
    assert out["last_event_id"] == "hash-2"
    assert out["events_applied"] == 2
    assert out["best_bid"] == 99
    assert out["best_ask"] == 101
    assert out["ofi_sum"] == 3


def test_cryptostruct_event_chain_fails_closed_on_opaque_predecessor_gap():
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_update("unexpected-predecessor", "hash-1", [[0, "99", "6", 1]]),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    assert out["status"] == "event_chain_gap"
    assert out["expected_previous_event_id"] == "snapshot-id"
    assert out["ofi_sum"] is None


def test_cryptostruct_snapshot_resets_chain_after_instrument_error():
    events = [
        _cs_snapshot("snapshot-id"),
        [5, 123456, NOW*1_000_000-2_000_000_000, "ERROR", "connection lost"],
        [5, 123456, NOW*1_000_000-1_500_000_000, "READY", ""],
        _cs_update("snapshot-id", "bad-chain", [[0, "99", "6", 1]]),
        _cs_snapshot("reconnected-snapshot",
                     timestamp_ns=NOW*1_000_000-1_000_000_000),
        _cs_update("reconnected-snapshot", "reconnected-update",
                   [[0, "99", "7", 1]],
                   timestamp_ns=NOW*1_000_000-500_000_000),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    assert out["status"] == "available"
    assert out["snapshot_count"] == 2
    assert out["last_event_id"] == "reconnected-update"
    assert out["events_applied"] == 1


def test_cryptostruct_event_chain_truncates_at_first_future_message_in_file_order():
    events = [
        _cs_snapshot("snapshot-id"),
        [6, 123456, "top-prev", "top-event",
         NOW*1_000_000-2_000_000_000, 0,
         [[0, "99", "5", 1], [1, "101", "4", 1]]],
        _cs_update("snapshot-id", "future-update",
                   [[0, "99", "8", 1]],
                   timestamp_ns=NOW*1_000_000+1),
        _cs_update("future-update", "later-lower-time",
                   [[0, "99", "9", 1]],
                   timestamp_ns=NOW*1_000_000-1),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    assert out["status"] == "available"
    assert out["last_event_id"] == "snapshot-id"
    assert out["future_events_truncated"] is True
    assert out["future_events_excluded"] == 2


def test_cryptostruct_event_chain_rejects_depth_window_exhaustion():
    events = [
        _cs_snapshot("snap"),
        _cs_update("snap", "u1", [[0, "99", "0", 1]]),
        _cs_update("u1", "u2", [[0, "98", "0", 1]]),
        _cs_update("u2", "u3", [[0, "97", "5", 1]]),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    assert out["status"] == "depth_window_exhausted"
    assert out["ofi_sum"] is None


def _cryptostruct_spot_header(**instrument_overrides):
    instrument = {
        "id": 123456, "code": "ETHUSD", "exchange_code": "binance_spot",
        "type": "spot", "is_inverse": False, "is_quanto": False,
        "multiplier": 1, "base_underlying_id": 101,
        "counter_underlying_id": 1,
    }
    instrument.update(instrument_overrides)
    return {
        "instrument": instrument,
        "underlyings": [
            {"id": 101, "code": "ETH", "type": "coin"},
            {"id": 1, "code": "USD", "type": "fiat"},
        ],
    }


def test_cryptostruct_native_adapter_maps_header_and_aggressor_trade_side():
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_update("snapshot-id", "book-update",
                   [[0, "99", "6", 1]],
                   timestamp_ns=NOW*1_000_000-1_000_000_000),
        [2, 123456, "trade-prev", "trade-event",
         NOW*1_000_000-500_000_000, 0,
         [[0, "100", "0.5", "trade-1", NOW*1_000_000-500_000_000],
          [1, "100", "0.25", "trade-2", NOW*1_000_000-500_000_000]]],
    ]
    out = analyze_cryptostruct_native_archive(
        _cryptostruct_spot_header(), events,
        observed_at_ns=NOW*1_000_000,
        max_book_age_ns=10_000_000_000,
        max_trade_age_ms=10_000,
    )
    assert out["status"] == "available"
    assert out["book"]["event_chain_verified"] is True
    assert out["trade_count"] == 2
    assert out["buy_notional"] == 50
    assert out["sell_notional"] == 25
    assert out["notional_unit"] == "USD"
    assert out["market_context"]["quantity_unit"] == "ETH"
    assert out["exchange_timestamp_used_for_alignment"] is False


def test_cryptostruct_native_adapter_rejects_inverse_and_quanto_contract_math():
    inverse = analyze_cryptostruct_native_archive(
        _cryptostruct_spot_header(is_inverse=True), [_cs_snapshot("s")],
        observed_at_ns=NOW*1_000_000,
    )
    quanto = analyze_cryptostruct_native_archive(
        _cryptostruct_spot_header(is_quanto=True), [_cs_snapshot("s")],
        observed_at_ns=NOW*1_000_000,
    )
    assert inverse["status"] == "unsupported_contract_math"
    assert quanto["status"] == "unsupported_contract_math"


def test_run_context_routes_cryptostruct_native_archive_and_remains_shadow_only():
    events = [
        _cs_snapshot("native-snapshot"),
        _cs_update("native-snapshot", "native-update",
                   [[0, "99", "6", 1]],
                   timestamp_ns=NOW*1_000_000-1_000_000_000),
        [2, 123456, "trade-prev", "trade-event",
         NOW*1_000_000-500_000_000, 0,
         [[0, "100", "0.5", "native-trade", NOW*1_000_000-500_000_000]]],
    ]
    out = run_context({
        "observed_at_ms": NOW,
        "instrument_id": "ETHUSD",
        "expected_interval_ms": 60_000,
        "order_flow_cryptostruct_native_archive": {
            "header": _cryptostruct_spot_header(),
            "events": events,
            "observed_at_ns": NOW*1_000_000,
            "max_book_age_ns": 10_000_000_000,
        },
    })
    lesson = out["lessons"]["8"]
    assert out["status"] == "shadow_only"
    assert lesson["archive_adapter"] == "cryptostruct_native_jsonl"
    assert lesson["book"]["event_chain_verified"] is True
    assert lesson["buy_notional"] == 50
    assert out["real_orders_enabled"] is False
    assert out["radar_mutation"] is False


def test_cryptostruct_opening_snapshot_uses_first_following_event_time():
    old_snapshot = _cs_snapshot(
        "old-snapshot", timestamp_ns=NOW*1_000_000-3_600_000_000_000,
    )
    first_event = [
        2, 123456, "trade-prev", "trade-id",
        NOW*1_000_000-1_000_000_000, 0,
        [[0, "100", "0.1", "fill-1", NOW*1_000_000-1_000_000_000]],
    ]
    out = replay_cryptostruct_orderbook_events(
        [old_snapshot, first_event],
        expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000,
        max_age_ns=5_000_000_000,
    )
    assert out["status"] == "available"
    assert out["events_applied"] == 0
    assert out["timestamp_ns"] == NOW*1_000_000-1_000_000_000
    assert out["snapshot_effective_timestamp_verified"] is True


def test_cryptostruct_opening_snapshot_is_unavailable_before_first_following_event():
    old_snapshot = _cs_snapshot(
        "old-snapshot", timestamp_ns=NOW*1_000_000-3_600_000_000_000,
    )
    future_event = [
        6, 123456, "top-prev", "top-event",
        NOW*1_000_000+1, 0, [[0, "99", "1", 1]],
    ]
    out = replay_cryptostruct_orderbook_events(
        [old_snapshot, future_event],
        expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000,
        max_age_ns=5_000_000_000,
    )
    assert out["status"] == "snapshot_not_yet_effective"


def test_cryptostruct_reconciles_depth_reduction_with_exact_timestamp_trade_fill():
    exchange_ts = NOW*1_000_000-800_000_000
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_trade_message(
            "trade-event",
            [[0, "101", "1", "trade-1", exchange_ts]],
            exchange_timestamp_ns=exchange_ts,
        ),
        _cs_update(
            "snapshot-id", "depth-event",
            [[1, "101", "3", 1]],
            exchange_timestamp_ns=exchange_ts,
        ),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    attribution = out["execution_attribution"]
    assert out["status"] == "available"
    assert attribution["matched_execution_quantity"] == 1
    assert attribution["exact_execution_match_count"] == 1
    assert attribution["unattributed_depth_reduction_quantity"] == 0
    assert attribution["unmatched_trade_quantity"] == 0
    assert attribution["cancellation_is_not_inferred"] is True


def test_cryptostruct_does_not_match_wrong_aggressor_side_to_depth_reduction():
    exchange_ts = NOW*1_000_000-800_000_000
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_trade_message(
            "trade-event",
            [[1, "101", "1", "trade-1", exchange_ts]],
            exchange_timestamp_ns=exchange_ts,
        ),
        _cs_update(
            "snapshot-id", "depth-event",
            [[1, "101", "3", 1]],
            exchange_timestamp_ns=exchange_ts,
        ),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    attribution = out["execution_attribution"]
    assert attribution["matched_execution_quantity"] == 0
    assert attribution["unattributed_depth_reduction_quantity"] == 1
    assert attribution["unmatched_trade_quantity"] == 1
    assert attribution["exact_execution_match_count"] == 0


def test_cryptostruct_does_not_match_different_exchange_trade_and_book_timestamps():
    book_exchange_ts = NOW*1_000_000-800_000_000
    trade_exchange_ts = book_exchange_ts+1
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_trade_message(
            "trade-event",
            [[0, "101", "1", "trade-1", trade_exchange_ts]],
            exchange_timestamp_ns=trade_exchange_ts,
        ),
        _cs_update(
            "snapshot-id", "depth-event",
            [[1, "101", "3", 1]],
            exchange_timestamp_ns=book_exchange_ts,
        ),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    attribution = out["execution_attribution"]
    assert attribution["matched_execution_quantity"] == 0
    assert attribution["unattributed_depth_reduction_quantity"] == 1
    assert attribution["unmatched_trade_quantity"] == 1


def test_cryptostruct_matches_trade_fill_even_when_depth_update_arrives_first():
    exchange_ts = NOW*1_000_000-800_000_000
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_update(
            "snapshot-id", "depth-event",
            [[1, "101", "3", 1]],
            exchange_timestamp_ns=exchange_ts,
        ),
        _cs_trade_message(
            "trade-event",
            [[0, "101", "1", "trade-1", exchange_ts]],
            exchange_timestamp_ns=exchange_ts,
        ),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    attribution = out["execution_attribution"]
    assert out["status"] == "available"
    assert attribution["matched_execution_quantity"] == 1
    assert attribution["unattributed_depth_reduction_quantity"] == 0
    assert attribution["unmatched_trade_quantity"] == 0


def test_cryptostruct_exact_match_is_labeled_candidate_not_causal_proof():
    exchange_ts = NOW*1_000_000-800_000_000
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_trade_message(
            "trade-event",
            [[0, "101", "1", "trade-1", exchange_ts]],
            exchange_timestamp_ns=exchange_ts,
        ),
        _cs_update(
            "snapshot-id", "depth-event",
            [[1, "101", "3", 1]],
            exchange_timestamp_ns=exchange_ts,
        ),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    attribution = out["execution_attribution"]
    assert attribution["matched_execution_quantity"] == 1
    assert attribution["execution_match_is_causal_proof"] is False
    assert attribution["match_interpretation"] == "exact_timestamp_price_side_coincidence_candidate_only"
    assert attribution["cancellation_is_not_inferred"] is True


def test_cryptostruct_missing_exchange_timestamp_never_creates_execution_match():
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_trade_message(
            "trade-event",
            [[0, "101", "1", "trade-1", 0]],
        ),
        _cs_update(
            "snapshot-id", "depth-event",
            [[1, "101", "3", 1]],
            exchange_timestamp_ns=0,
        ),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    attribution = out["execution_attribution"]
    assert attribution["matched_execution_quantity"] == 0
    assert attribution["depth_reduction_without_exchange_timestamp"] == 1
    assert attribution["trade_fill_without_exchange_timestamp"] == 1
    assert attribution["execution_match_is_causal_proof"] is False


def test_cryptostruct_execution_attribution_deduplicates_exact_trade_ids():
    exchange_ts = NOW*1_000_000-800_000_000
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_trade_message(
            "trade-event-1",
            [[0, "101", "1", "duplicate-trade", exchange_ts]],
            exchange_timestamp_ns=exchange_ts,
        ),
        _cs_trade_message(
            "trade-event-2",
            [[0, "101", "1", "duplicate-trade", exchange_ts]],
            exchange_timestamp_ns=exchange_ts,
        ),
        _cs_update(
            "snapshot-id", "depth-event",
            [[1, "101", "3", 1]],
            exchange_timestamp_ns=exchange_ts,
        ),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    attribution = out["execution_attribution"]
    assert attribution["status"] == "available"
    assert attribution["duplicate_trade_fill_count"] == 1
    assert attribution["trade_fill_observation_count"] == 1
    assert attribution["matched_execution_quantity"] == 1


def test_cryptostruct_execution_attribution_withholds_metrics_on_conflicting_trade_ids():
    exchange_ts = NOW*1_000_000-800_000_000
    events = [
        _cs_snapshot("snapshot-id"),
        _cs_trade_message(
            "trade-event-1",
            [[0, "101", "1", "conflicted-trade", exchange_ts]],
            exchange_timestamp_ns=exchange_ts,
        ),
        _cs_trade_message(
            "trade-event-2",
            [[0, "101", "2", "conflicted-trade", exchange_ts]],
            exchange_timestamp_ns=exchange_ts,
        ),
        _cs_update(
            "snapshot-id", "depth-event",
            [[1, "101", "3", 1]],
            exchange_timestamp_ns=exchange_ts,
        ),
    ]
    out = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=123456,
        observed_at_ns=NOW*1_000_000, max_age_ns=10_000_000_000,
    )
    attribution = out["execution_attribution"]
    assert attribution["status"] == "unverified_conflicting_trade_ids"
    assert attribution["conflicting_trade_fill_id_count"] == 1
    assert attribution["matched_execution_quantity"] is None
    assert attribution["unattributed_depth_reduction_quantity"] is None



DERIVATIVES_MARKET_CONTEXT = {
    "venue": "BINANCE",
    "instrument_id": "BTCUSDT",
    "contract_type": "perpetual",
    "quote_currency": "USDT",
    "contract_multiplier": 1.0,
}


def _derivative_row(**values):
    return {**DERIVATIVES_MARKET_CONTEXT, **values}


def test_derivatives_strict_market_context_verifies_all_three_streams():
    out = analyze_derivatives_context(
        [_derivative_row(timestamp_ms=NOW-3000, rate=0.0001,
                         unit="fraction_per_8h")],
        [_derivative_row(timestamp_ms=NOW-2000, value=1000,
                         unit="contracts")],
        [_derivative_row(timestamp_ms=NOW-1000, quantity=2,
                         unit="contracts", side="unknown",
                         source_side_code=0, bankruptcy_price=62000,
                         liquidation_id="liq-1")],
        observed_at_ms=NOW,
        expected_market_context=DERIVATIVES_MARKET_CONTEXT,
    )
    assert out["status"] == "available"
    assert out["market_context_status"] == "verified"
    assert out["instrument_identity_checked"] is True
    assert out["coverage"]["all_three_streams_available"] is True
    assert out["open_interest"]["value"] == 1000
    assert out["liquidations"][0]["side"] == "unknown"
    assert out["liquidations"][0]["source_side_code"] == 0
    assert out["liquidations"][0]["bankruptcy_price"] == 62000
    assert out["score"] is None


def test_derivatives_rejects_wrong_venue_contract_or_multiplier():
    rows = [
        _derivative_row(timestamp_ms=NOW-1000, rate=0.0001,
                        unit="fraction_per_8h", venue="BYBIT"),
        _derivative_row(timestamp_ms=NOW-1000, value=100,
                        unit="contracts", contract_multiplier=0.01),
        _derivative_row(timestamp_ms=NOW-1000, quantity=1,
                        unit="contracts", side="unknown",
                        contract_type="future", liquidation_id="liq-2"),
    ]
    out = analyze_derivatives_context(
        [rows[0]], [rows[1]], [rows[2]], observed_at_ms=NOW,
        expected_market_context=DERIVATIVES_MARKET_CONTEXT,
    )
    assert out["status"] == "insufficient_data"
    assert out["funding"] is None
    assert out["open_interest"] is None
    assert out["liquidations"] == []
    assert out["rejected"]["market_context_mismatch"] == 3


def test_derivatives_rejects_mixed_instruments_without_explicit_context():
    out = analyze_derivatives_context(
        [{"timestamp_ms": NOW-1000, "rate": 0.001, "unit": "fraction",
          "instrument_id": "BTCUSDT"}],
        [{"timestamp_ms": NOW-1000, "value": 100, "unit": "contracts",
          "instrument_id": "ETHUSDT"}],
        [], observed_at_ms=NOW,
    )
    assert out["status"] == "invalid_data"
    assert out["funding"] is None
    assert out["open_interest"] is None
    assert out["market_context_status"] == "mixed_instruments_rejected"


def test_derivatives_quarantines_conflicting_same_timestamp_snapshots():
    out = analyze_derivatives_context(
        [
            {"timestamp_ms": NOW-1000, "rate": 0.001, "unit": "fraction"},
            {"timestamp_ms": NOW-1000, "rate": 0.002, "unit": "fraction"},
        ],
        [
            {"timestamp_ms": NOW-1000, "value": 100, "unit": "contracts"},
            {"timestamp_ms": NOW-1000, "value": 125, "unit": "contracts"},
        ],
        [], observed_at_ms=NOW,
    )
    assert out["status"] == "insufficient_data"
    assert out["funding"] is None
    assert out["open_interest"] is None
    assert out["rejected"]["invalid"] == 2
    assert out["score"] is None


def test_derivatives_deduplicates_identical_snapshots_and_marks_partial():
    funding = {"timestamp_ms": NOW-1000, "rate": 0.001, "unit": "fraction"}
    oi = {"timestamp_ms": NOW-1000, "value": 100, "unit": "contracts"}
    out = analyze_derivatives_context(
        [funding, dict(funding)], [oi, dict(oi)], [], observed_at_ms=NOW
    )
    assert out["funding"]["rate"] == 0.001
    assert out["open_interest"]["value"] == 100
    assert out["rejected"]["duplicate"] == 2
    assert out["status"] == "partial"


def test_derivatives_run_context_accepts_strict_context_and_stays_read_only():
    payload = {
        "observed_at_ms": NOW,
        "instrument_id": "BTCUSDT",
        "derivatives_market_context": DERIVATIVES_MARKET_CONTEXT,
        "funding": [_derivative_row(timestamp_ms=NOW-1000, rate=0.001,
                                    unit="fraction_per_8h")],
        "open_interest": [_derivative_row(timestamp_ms=NOW-1000, value=100,
                                          unit="contracts")],
        "liquidations": [_derivative_row(timestamp_ms=NOW-1000, quantity=1,
                                         unit="contracts", side="unknown",
                                         liquidation_id="liq-3")],
    }
    out = run_context(payload)
    lesson = out["lessons"]["9"]
    assert out["status"] == "shadow_only"
    assert lesson["market_context_status"] == "verified"
    assert lesson["coverage"]["all_three_streams_available"] is True
    assert out["read_only"] is True
    assert out["radar_mutation"] is False
    assert out["real_orders_enabled"] is False
    assert out["score_1_to_10"] is None


def test_derivatives_invalid_expected_market_context_fails_closed():
    out = analyze_derivatives_context(
        [], [], [], observed_at_ms=NOW,
        expected_market_context={"venue": "BINANCE", "instrument_id": "BTCUSDT"},
    )
    assert out["status"] == "invalid_request"
    assert out["funding"] is None
    assert out["open_interest"] is None
    assert out["score"] is None



def _cryptostruct_derivatives_header():
    return {
        "instrument": {
            "id": 4242, "code": "BTCUSDT", "exchange_code": "bybit",
            "type": "perpetual", "multiplier": 0.001,
            "is_inverse": False, "is_quanto": False,
            "funding_interval": "28800",
            "base_underlying_id": 1, "counter_underlying_id": 2,
        },
        "underlyings": [
            {"id": 1, "code": "BTC"},
            {"id": 2, "code": "USDT"},
        ],
    }


def _cryptostruct_derivatives_events(chain_gap=False):
    ns = NOW * 1_000_000
    return [
        [9, 4242, "0", "fund-1", ns-4_000_000_000,
         ns-4_000_000_000,
         ["0.00010", ns+20_000_000_000, "0.00008"]],
        [18, 4242, "0", "oi-1", ns-3_000_000_000,
         ns-3_000_000_000, "1000"],
        [17, 4242, "0", "liq-1", ns-2_000_000_000,
         ns-2_000_000_000,
         [[0, "62000", "2", ns-2_100_000_000]]],
        [18, 4242, "wrong-prev" if chain_gap else "oi-1", "oi-2",
         ns-1_000_000_000, ns-1_000_000_000, "1100"],
    ]


def test_cryptostruct_derivatives_archive_replays_funding_oi_and_liquidations():
    from backend.learning.storm_genesis_context import (
        analyze_cryptostruct_derivatives_archive,
    )
    out = analyze_cryptostruct_derivatives_archive(
        _cryptostruct_derivatives_header(),
        _cryptostruct_derivatives_events(),
        observed_at_ns=NOW*1_000_000,
    )
    assert out["status"] == "available"
    assert out["archive_adapter"] == "cryptostruct_native_derivatives_jsonl"
    assert out["funding"]["rate"] == 0.0001
    assert out["funding"]["unit"] == "fraction_per_28800s"
    assert out["funding"]["predicted_rate"] == 0.00008
    assert out["funding"]["funding_interval_ms"] == 28_800_000
    assert out["open_interest"]["value"] == 1100
    assert out["open_interest"]["unit"] == "contracts"
    assert out["open_interest"]["change"] == 100
    assert out["open_interest"]["base_units_value"] == 1.1
    assert out["liquidations"][0]["quantity"] == 2
    assert out["liquidations"][0]["base_units_quantity"] == 0.002
    assert out["liquidations"][0]["side"] == "unknown"
    assert out["liquidations"][0]["source_side_code"] == 0
    assert out["liquidations"][0]["bankruptcy_price"] == 62000
    assert out["liquidation_side_interpretation"] == "unknown_not_defined_by_source_spec"
    assert out["liquidation_price_semantics"] == "bankruptcy_price_not_execution_price"
    assert out["stream_chain_gaps"] == 0
    assert out["coverage"]["all_three_streams"] is True
    assert out["score"] is None


def test_cryptostruct_derivatives_archive_marks_stream_chain_gap_partial():
    from backend.learning.storm_genesis_context import (
        analyze_cryptostruct_derivatives_archive,
    )
    out = analyze_cryptostruct_derivatives_archive(
        _cryptostruct_derivatives_header(),
        _cryptostruct_derivatives_events(chain_gap=True),
        observed_at_ns=NOW*1_000_000,
    )
    assert out["status"] == "partial"
    assert out["stream_chains"]["open_interest"]["gaps"] == 1
    assert out["open_interest"]["value"] == 1100
    assert out["score"] is None


def test_cryptostruct_derivatives_archive_rejects_inverse_contract_math():
    from backend.learning.storm_genesis_context import (
        analyze_cryptostruct_derivatives_archive,
    )
    header = _cryptostruct_derivatives_header()
    header["instrument"]["is_inverse"] = True
    out = analyze_cryptostruct_derivatives_archive(
        header, _cryptostruct_derivatives_events(),
        observed_at_ns=NOW*1_000_000,
    )
    assert out["status"] == "unsupported_contract_math"
    assert out["funding"] is None
    assert out["open_interest"] is None
    assert out["liquidations"] == []


def test_run_context_routes_native_derivatives_archive_read_only():
    from backend.learning.storm_genesis_context import (
        analyze_cryptostruct_derivatives_archive,
    )
    out = run_context({
        "observed_at_ms": NOW,
        "derivatives_cryptostruct_native_archive": {
            "header": _cryptostruct_derivatives_header(),
            "events": _cryptostruct_derivatives_events(),
            "observed_at_ns": NOW*1_000_000,
        },
    })
    lesson = out["lessons"]["9"]
    assert out["status"] == "shadow_only"
    assert lesson["archive_adapter"] == "cryptostruct_native_derivatives_jsonl"
    assert lesson["status"] == "available"
    assert out["read_only"] is True
    assert out["radar_mutation"] is False
    assert out["real_orders_enabled"] is False
    assert out["score_1_to_10"] is None
    assert out["verdict"] == "NOT_EVALUATED"



def test_cryptostruct_derivatives_archive_uses_latest_funding_republication():
    from backend.learning.storm_genesis_context import (
        analyze_cryptostruct_derivatives_archive,
    )
    events = _cryptostruct_derivatives_events()
    ns = NOW*1_000_000
    events.insert(1, [
        9, 4242, "fund-1", "fund-2", ns-1_000_000_000,
        ns-1_000_000_000,
        ["0.00012", ns+20_000_000_000, "0.00009"],
    ])
    out = analyze_cryptostruct_derivatives_archive(
        _cryptostruct_derivatives_header(), events,
        observed_at_ns=ns,
    )
    assert out["funding"]["rate"] == 0.00012
    assert out["funding"]["predicted_rate"] == 0.00009
    assert out["funding_revision_count"] == 1
    assert out["status"] == "available"


def test_cryptostruct_derivatives_archive_marks_instrument_error_partial():
    from backend.learning.storm_genesis_context import (
        analyze_cryptostruct_derivatives_archive,
    )
    events = _cryptostruct_derivatives_events()
    ns = NOW*1_000_000
    events.insert(2, [5, 4242, ns-2_500_000_000, "ERROR", "test disconnect"])
    events.insert(3, [5, 4242, ns-2_400_000_000, "READY", ""])
    out = analyze_cryptostruct_derivatives_archive(
        _cryptostruct_derivatives_header(), events,
        observed_at_ns=ns,
    )
    assert out["instrument_state_error_count"] == 1
    assert out["instrument_state_ready_count"] == 1
    assert out["status"] == "partial"



def test_cryptostruct_derivatives_archive_skips_uninitialized_zero_oi():
    from backend.learning.storm_genesis_context import (
        analyze_cryptostruct_derivatives_archive,
    )
    events = _cryptostruct_derivatives_events()
    ns = NOW*1_000_000
    events.insert(2, [
        18, 4242, "oi-1", "oi-zero", ns-2_500_000_000,
        ns-2_500_000_000, "0",
    ])
    # Repair the next OI event predecessor to follow the zero placeholder.
    events[-1][2] = "oi-zero"
    out = analyze_cryptostruct_derivatives_archive(
        _cryptostruct_derivatives_header(), events, observed_at_ns=ns,
    )
    assert out["open_interest"]["value"] == 1100
    assert out["open_interest_zero_placeholder_count"] == 1
    assert out["archive_rejected"]["invalid_open_interest"] == 0
    assert out["status"] == "available"



def test_cryptostruct_derivatives_archive_marks_funding_chain_gap_partial():
    from backend.learning.storm_genesis_context import (
        analyze_cryptostruct_derivatives_archive,
    )
    events = _cryptostruct_derivatives_events()
    ns = NOW*1_000_000
    events.insert(1, [
        9, 4242, "wrong-predecessor", "fund-gap", ns-1_000_000_000,
        ns-1_000_000_000,
        ["0.00012", ns+20_000_000_000, "0.00009"],
    ])
    out = analyze_cryptostruct_derivatives_archive(
        _cryptostruct_derivatives_header(), events, observed_at_ns=ns,
    )
    assert out["status"] == "partial"
    assert out["stream_chains"]["funding"]["gaps"] == 1
    assert out["stream_chain_gaps"] == 1
    assert out["funding"]["rate"] == 0.00012
    assert out["score"] is None


def test_breadth_missing_asset_availability_never_certifies_complete_universe():
    assets = _breadth_assets()
    assets[1].pop("available_at_ms")
    out = analyze_market_breadth(
        assets, observed_at_ms=NOW,
        universe_metadata=_universe_metadata(len(assets)),
    )
    assert out["asset_count"] == 3
    assert out["status"] == "partial"
    assert out["universe_complete"] is False
    assert out["btc_dominance_pct"] is None


def test_breadth_rejects_invalid_explicit_asset_availability_timestamp():
    for invalid_time in (True, NOW + 0.5, "not-a-time"):
        assets = _breadth_assets()
        assets[1]["available_at_ms"] = invalid_time
        out = analyze_market_breadth(
            assets, observed_at_ms=NOW,
            universe_metadata=_universe_metadata(len(assets)),
        )
        assert out["status"] == "partial"
        assert out["rejected"]["invalid"] == 1
        assert out["universe_complete"] is False
        assert out["btc_dominance_pct"] is None


def test_run_context_routes_lesson10_breadth_read_only_without_final_score():
    assets = _breadth_assets()
    out = run_context({
        "observed_at_ms": NOW,
        "assets": assets,
        "universe_metadata": _universe_metadata(len(assets)),
    })
    lesson = out["lessons"]["10"]
    assert out["status"] == "shadow_only"
    assert lesson["status"] == "available"
    assert lesson["asset_count"] == 3
    assert lesson["advancers"] == 1
    assert lesson["decliners"] == 1
    assert lesson["unchanged"] == 1
    assert lesson["btc_dominance_pct"] == (100/175)*100
    assert lesson["score"] is None
    assert out["read_only"] is True
    assert out["radar_mutation"] is False
    assert out["candidate_membership_mutation"] is False
    assert out["candidate_order_mutation"] is False
    assert out["candidate_rank_mutation"] is False
    assert out["real_orders_enabled"] is False
    assert out["score_1_to_10"] is None
    assert out["verdict"] == "NOT_EVALUATED"


def test_breadth_rejects_asset_availability_before_its_snapshot_time():
    assets = _breadth_assets()
    assets[1]["available_at_ms"] = NOW - 1
    out = analyze_market_breadth(
        assets, observed_at_ms=NOW,
        universe_metadata=_universe_metadata(len(assets)),
    )
    assert out["status"] == "partial"
    assert out["rejected"]["invalid"] == 1
    assert out["universe_complete"] is False
    assert out["btc_dominance_pct"] is None


def test_breadth_rejects_universe_metadata_available_before_snapshot():
    meta = _universe_metadata(3)
    meta["available_at_ms"] = NOW - 1
    out = analyze_market_breadth(
        _breadth_assets(), observed_at_ms=NOW, universe_metadata=meta,
    )
    assert out["status"] == "partial"
    assert out["universe_complete"] is False
    assert out["btc_dominance_pct"] is None


def test_run_context_passes_binance_btc_pair_symbol_to_lesson10():
    assets = [
        {"timestamp_ms": NOW, "available_at_ms": NOW, "symbol": "BTCUSDT",
         "return_pct": 2.5, "is_listed": True},
        {"timestamp_ms": NOW, "available_at_ms": NOW, "symbol": "ETHUSDT",
         "return_pct": 1.0, "is_listed": True},
    ]
    meta = _universe_metadata(2)
    out = run_context({
        "observed_at_ms": NOW,
        "assets": assets,
        "breadth_btc_symbol": "BTCUSDT",
        "universe_metadata": meta,
    })
    lesson = out["lessons"]["10"]
    assert lesson["status"] == "available"
    assert lesson["btc_return_pct"] == 2.5
    assert lesson["relative_breadth_vs_btc_pct"] == -0.75
    assert lesson["score"] is None
    assert out["read_only"] is True
    assert out["radar_mutation"] is False
    assert out["real_orders_enabled"] is False


def test_derivatives_without_instrument_identity_cannot_be_fully_available():
    out = analyze_derivatives_context(
        [{"timestamp_ms": NOW - 1_000, "rate": 0.0001, "unit": "fraction_per_8h"}],
        [{"timestamp_ms": NOW - 1_000, "value": 1_200, "unit": "contracts"}],
        [], observed_at_ms=NOW,
    )
    assert out["status"] == "partial"
    assert out["funding"] is not None
    assert out["open_interest"] is not None
    assert out["instrument_identity_checked"] is False
    assert out["instrument_identity_unverified"] is True


def test_derivatives_instrument_id_alone_is_not_full_contract_verification():
    rows = [
        {"timestamp_ms": NOW - 3_000, "rate": 0.0001, "unit": "fraction_per_8h",
         "instrument_id": "BTCUSDT"},
        {"timestamp_ms": NOW - 2_000, "value": 1_200, "unit": "contracts",
         "instrument_id": "BTCUSDT"},
        {"timestamp_ms": NOW - 1_000, "quantity": 2, "unit": "contracts",
         "side": "unknown", "instrument_id": "BTCUSDT"},
    ]
    out = analyze_derivatives_context(
        [rows[0]], [rows[1]], [rows[2]], observed_at_ms=NOW,
        expected_instrument_id="BTCUSDT",
    )
    assert out["status"] == "partial"
    assert out["instrument_identity_checked"] is True
    assert out["instrument_identity_unverified"] is False
    assert out["market_context_unverified"] is True
    assert out["market_context_status"] == "instrument_id_checked"
