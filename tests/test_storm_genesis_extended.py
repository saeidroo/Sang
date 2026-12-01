from backend.learning.storm_genesis_extended import (
    analyze_crowd_sentiment,
    analyze_news_event_risk,
    analyze_token_supply_schedule,
    estimate_execution_cost,
    run_lessons_16_to_19,
)

NOW = 1_800_000_000_000


def _feed():
    return {
        "source_id": "aggregator-feed-v1",
        "observed_at_ms": NOW - 500,
        "available_at_ms": NOW - 400,
        "coverage_start_ms": NOW - 86_400_000,
        "coverage_end_ms": NOW - 500,
    }


def test_lesson16_accepts_future_scheduled_event_only_when_published_before_cutoff():
    events = [{
        "event_id": "fed-meeting-1", "source_id": "wire-a",
        "source_group": "independent-wire-a", "asset_ids": ["BTC", "ETH"],
        "category": "macro_rate_decision", "impact_direction": "unknown",
        "severity": 5, "published_at_ms": NOW - 1000,
        "available_at_ms": NOW - 900, "event_time_ms": NOW + 3_600_000,
    }]
    out = analyze_news_event_risk(
        events, observed_at_ms=NOW, feed_metadata=_feed(), feed_complete=True,
        max_age_ms=5_000,
    )
    assert out["status"] == "available"
    assert out["event_count"] == 1
    assert out["material_event_ids"] == ["fed-meeting-1"]
    assert out["uncorroborated_event_ids"] == ["fed-meeting-1"]
    assert out["directional_trade_signal"] is False
    assert out["score"] is None


def test_lesson16_rejects_future_information_and_marks_incomplete_feed_partial():
    events = [{
        "event_id": "future", "source_id": "wire-a",
        "source_group": "wire-a", "asset_ids": ["BTC"],
        "category": "listing", "impact_direction": "bullish", "severity": 3,
        "published_at_ms": NOW + 1, "available_at_ms": NOW + 2,
        "event_time_ms": NOW + 3,
    }]
    out = analyze_news_event_risk(
        events, observed_at_ms=NOW, feed_metadata=_feed(), feed_complete=False,
        max_age_ms=5_000,
    )
    assert out["status"] == "partial"
    assert out["rejected"]["future_or_unavailable"] == 1
    assert out["event_ids"] == []


def test_lesson16_requires_explicit_freshness_and_rejects_stale_news():
    events = [{
        "event_id": "stale-news", "source_id": "wire-a",
        "source_group": "group-a", "asset_ids": ["BTC"],
        "category": "macro_rate_decision", "impact_direction": "unknown",
        "severity": 5, "published_at_ms": NOW - 10_000,
        "available_at_ms": NOW - 9_000, "event_time_ms": NOW - 8_000,
    }]
    missing_policy = analyze_news_event_risk(
        events, observed_at_ms=NOW, feed_metadata=_feed(), feed_complete=True
    )
    assert missing_policy["status"] == "invalid_request"
    stale = analyze_news_event_risk(
        events, observed_at_ms=NOW, feed_metadata=_feed(), feed_complete=True,
        max_age_ms=5_000,
    )
    assert stale["status"] == "partial"
    assert stale["rejected"]["stale"] == 1
    assert stale["event_ids"] == []


def test_lesson16_corroborates_same_event_without_counting_it_twice():
    events = []
    for source, group in [("wire-a", "group-a"), ("wire-b", "group-b")]:
        events.append({
            "event_id": "exploit-1", "source_id": source,
            "source_group": group, "asset_ids": ["XYZ"],
            "category": "security_incident", "impact_direction": "bearish",
            "severity": 5, "published_at_ms": NOW - 1000,
            "available_at_ms": NOW - 900, "event_time_ms": NOW - 800,
        })
    out = analyze_news_event_risk(
        events, observed_at_ms=NOW, feed_metadata=_feed(), feed_complete=True,
        max_age_ms=5_000,
    )
    assert out["event_count"] == 1
    assert out["corroborated_event_ids"] == ["exploit-1"]
    assert out["events"][0]["source_count"] == 2


def _sentiment_observations():
    return [
        {
            "observation_id": "social-a", "asset_id": "BTC",
            "source_id": "social-a-provider", "source_group": "social-a",
            "observed_at_ms": NOW - 1000, "available_at_ms": NOW - 900,
            "sentiment_score": 0.8, "sample_count": 100,
            "unique_author_count": 60, "bot_fraction": 0.05,
            "event_ids": ["headline-1"],
        },
        {
            "observation_id": "social-b", "asset_id": "BTC",
            "source_id": "social-b-provider", "source_group": "social-b",
            "observed_at_ms": NOW - 1000, "available_at_ms": NOW - 900,
            "sentiment_score": 0.6, "sample_count": 50,
            "unique_author_count": 30, "bot_fraction": 0.10,
            "event_ids": ["headline-2"],
        },
    ]


def _sentiment_policy():
    return {
        "min_source_groups": 2, "min_unique_authors": 50,
        "max_age_ms": 60_000, "max_source_concentration": 0.75,
        "max_bot_fraction": 0.50, "bullish_threshold": 0.20,
        "bearish_threshold": -0.20,
    }


def test_lesson17_uses_source_group_balanced_sentiment_and_emits_stance():
    out = analyze_crowd_sentiment(
        _sentiment_observations(), observed_at_ms=NOW,
        feed_metadata=_feed(), feed_complete=True, policy=_sentiment_policy(),
    )
    summary = out["asset_summaries"]["BTC"]
    assert out["status"] == "available"
    assert summary["median_source_balanced_sentiment"] == 0.7
    assert summary["stance"] == "supports"
    assert summary["source_group_count"] == 2
    assert out["event_ids"] == ["headline-1", "headline-2"]
    assert out["raw_social_posts_used"] is False


def test_lesson17_blocks_concentrated_or_bot_heavy_sentiment():
    rows = _sentiment_observations()
    rows[1]["source_group"] = "social-a"
    rows[1]["bot_fraction"] = 0.95
    out = analyze_crowd_sentiment(
        rows, observed_at_ms=NOW, feed_metadata=_feed(),
        feed_complete=True, policy=_sentiment_policy(),
    )
    assert out["status"] == "partial"
    assert out["asset_summaries"]["BTC"]["stance"] == "unknown"
    assert out["asset_summaries"]["BTC"]["source_concentration_ok"] is False


def test_lesson17_does_not_double_count_authors_across_same_group_snapshots():
    rows = _sentiment_observations()
    repeated_snapshot = dict(rows[0])
    repeated_snapshot["observation_id"] = "social-a-repeat"
    rows.append(repeated_snapshot)
    policy = _sentiment_policy()
    policy["min_unique_authors"] = 100
    policy["max_source_concentration"] = 0.90
    out = analyze_crowd_sentiment(
        rows, observed_at_ms=NOW, feed_metadata=_feed(),
        feed_complete=True, policy=policy,
    )
    summary = out["asset_summaries"]["BTC"]
    assert summary["reported_source_unique_author_count_sum"] == 90
    assert summary["sample_count_total"] == 150
    assert summary["sample_count_aggregation"] == "sum_of_group_maxima"
    assert summary["bot_fraction_aggregation"] == "sample_weighted_median_per_source_group"
    assert summary["author_count_aggregation"].startswith("sum_of_group_maxima")
    assert summary["status"] == "partial"
    assert summary["stance"] == "unknown"


def test_lesson17_repeated_snapshot_cannot_dilute_group_bot_fraction():
    rows = _sentiment_observations()
    rows[0]["bot_fraction"] = 0.0
    rows[1]["bot_fraction"] = 0.50
    repeated = dict(rows[0])
    repeated["observation_id"] = "social-a-repeat"
    rows.append(repeated)
    policy = _sentiment_policy()
    policy["max_source_concentration"] = 0.85
    policy["max_bot_fraction"] = 0.12
    out = analyze_crowd_sentiment(
        rows, observed_at_ms=NOW, feed_metadata=_feed(),
        feed_complete=True, policy=policy,
    )
    summary = out["asset_summaries"]["BTC"]
    assert summary["sample_count_total"] == 150
    assert summary["weighted_bot_fraction"] > 0.12
    assert summary["status"] == "partial"
    assert summary["stance"] == "unknown"


def test_lesson17_rejects_future_availability_and_stale_observations():
    rows = _sentiment_observations()
    rows[0]["available_at_ms"] = NOW + 1
    rows[1]["observed_at_ms"] = NOW - 1_000_000
    out = analyze_crowd_sentiment(
        rows, observed_at_ms=NOW, feed_metadata=_feed(),
        feed_complete=True, policy=_sentiment_policy(),
    )
    assert out["status"] == "partial"
    assert out["rejected"]["future_or_unavailable"] == 1
    assert out["rejected"]["stale"] == 1


def test_lesson17_rejects_reused_observation_id_with_conflicting_provenance_or_events():
    for field, conflicting_value in (
        ("source_id", "forged-provider"),
        ("event_ids", ["different-headline"]),
    ):
        rows = _sentiment_observations()
        duplicate = dict(rows[0])
        duplicate[field] = conflicting_value
        rows.append(duplicate)
        out = analyze_crowd_sentiment(
            rows, observed_at_ms=NOW, feed_metadata=_feed(),
            feed_complete=True, policy=_sentiment_policy(),
        )
        assert out["status"] == "partial"
        assert out["rejected"]["duplicate_conflict"] == 1
        summary = out["asset_summaries"]["BTC"]
        assert "social-a" not in summary["observation_ids"]
        assert summary["source_provenance_conflict"] is True
        assert summary["status"] == "partial"
        assert summary["stance"] == "unknown"
        assert "social-a-provider" not in out["source_ids"]


def test_lesson17_rejects_invalid_policy_instead_of_using_magic_thresholds():
    out = analyze_crowd_sentiment(
        [], observed_at_ms=NOW, feed_metadata=_feed(),
        feed_complete=True, policy={"min_source_groups": 1},
    )
    assert out["status"] == "invalid_request"


def _supply_events():
    return [{
        "event_id": "unlock-q1", "asset_id": "XYZ",
        "source_id": "tokenomics-provider", "event_type": "unlock",
        "event_time_ms": NOW + 86_400_000, "published_at_ms": NOW - 1000,
        "available_at_ms": NOW - 900, "amount": 500,
        "amount_unit": "XYZ", "circulating_supply_before": 10_000,
        "supply_unit": "XYZ",
    }]


def _supply_policy():
    return {"lookback_ms": 30 * 86_400_000,
            "lookahead_ms": 90 * 86_400_000}


def test_lesson18_measures_announced_future_unlock_without_claiming_selling():
    out = analyze_token_supply_schedule(
        _supply_events(), observed_at_ms=NOW, feed_metadata=_feed(),
        schedule_complete=True, policy=_supply_policy(),
    )
    assert out["status"] == "available"
    assert out["events"][0]["pct_of_circulating"] == 5.0
    assert out["asset_totals"]["XYZ"]["announced_release_pct"] == 5.0
    assert out["unlock_or_vesting_is_not_proof_of_selling"] is True
    assert out["event_execution_is_not_verified"] is True
    assert out["asset_total_percentage_semantics"].startswith("sum_of_event_level_percentages")


def test_lesson18_rejects_unannounced_or_future_available_supply_events():
    events = _supply_events()
    events[0]["available_at_ms"] = NOW + 1
    out = analyze_token_supply_schedule(
        events, observed_at_ms=NOW, feed_metadata=_feed(),
        schedule_complete=True, policy=_supply_policy(),
    )
    assert out["status"] == "partial"
    assert out["rejected"]["future_or_unavailable"] == 1


def test_lesson18_rejects_overflow_when_aggregating_supply_percentages():
    events = _supply_events()
    events[0]["amount"] = 1e306
    events[0]["circulating_supply_before"] = 1
    second = dict(events[0])
    second["event_id"] = "unlock-q2"
    second["event_time_ms"] += 1
    events.append(second)
    out = analyze_token_supply_schedule(
        events, observed_at_ms=NOW, feed_metadata=_feed(),
        schedule_complete=True, policy=_supply_policy(),
    )
    assert out["status"] == "partial"
    assert out["rejected"]["malformed"] == 1
    assert out["asset_totals"]["XYZ"]["announced_release_pct"] == 1e308
    assert out["asset_totals"]["XYZ"]["event_ids"] == ["unlock-q1"]


def test_lesson18_rejects_underflowed_event_percentage():
    events = _supply_events()
    events[0]["amount"] = 1e-300
    events[0]["circulating_supply_before"] = 1e300
    out = analyze_token_supply_schedule(
        events, observed_at_ms=NOW, feed_metadata=_feed(),
        schedule_complete=True, policy=_supply_policy(),
    )
    assert out["status"] == "partial"
    assert out["rejected"]["malformed"] == 1
    assert out["events"] == []


def test_lesson18_requires_matching_supply_units_and_complete_schedule():
    events = _supply_events()
    events[0]["supply_unit"] = "USD"
    out = analyze_token_supply_schedule(
        events, observed_at_ms=NOW, feed_metadata=_feed(),
        schedule_complete=False, policy=_supply_policy(),
    )
    assert out["status"] == "partial"
    assert out["rejected"]["malformed"] == 1
    assert out["asset_totals"] == {}


def _book():
    return {
        "source_id": "exchange-orderbook",
        "snapshot_id": "book-123",
        "instrument_id": "BTC-USDT",
        "quote_currency": "USDT",
        "timestamp_ms": NOW - 200,
        "available_at_ms": NOW - 100,
        "bids": [
            {"price": 99.0, "quantity_base": 100.0},
            {"price": 98.0, "quantity_base": 100.0},
        ],
        "asks": [
            {"price": 101.0, "quantity_base": 100.0},
            {"price": 102.0, "quantity_base": 100.0},
        ],
    }


def _execution_policy():
    return {
        "target_notional_quote": 1000.0,
        "taker_fee_bps": 2.0,
        "max_round_trip_cost_bps": 250.0,
        "max_age_ms": 60_000,
        "expected_instrument_id": "BTC-USDT",
        "expected_quote_currency": "USDT",
    }


def test_lesson19_computes_two_sided_slippage_fees_and_policy_gate():
    out = estimate_execution_cost(
        _book(), observed_at_ms=NOW, policy=_execution_policy()
    )
    assert out["status"] == "available"
    assert out["spread_bps"] == 200.0
    assert out["buy_slippage_bps"] > 0
    assert out["sell_slippage_bps"] > 0
    assert out["estimated_round_trip_cost_bps"] == 204.0
    assert out["round_trip_within_policy"] is True
    assert out["stance"] == "supports"
    assert out["stance_semantics"] == "execution_feasibility_only"
    assert out["order_submitted"] is False


def test_lesson19_blocks_insufficient_depth_instead_of_extrapolating():
    book = _book()
    book["asks"] = [{"price": 101.0, "quantity_base": 1.0}]
    out = estimate_execution_cost(
        book, observed_at_ms=NOW, policy=_execution_policy()
    )
    assert out["status"] == "partial"
    assert out["execution_gate"] == "blocked_insufficient_or_invalid_depth"


def test_lesson19_rejects_unsorted_or_crossed_order_book():
    book = _book()
    book["asks"] = list(reversed(book["asks"]))
    out = estimate_execution_cost(
        book, observed_at_ms=NOW, policy=_execution_policy()
    )
    assert out["status"] == "partial"
    assert out["buy_depth_status"] == "invalid_book_order"


def test_lesson19_rejects_stale_book_snapshot():
    book = _book()
    book["timestamp_ms"] = NOW - 120_000
    book["available_at_ms"] = NOW - 119_900
    policy = {**_execution_policy(), "max_age_ms": 60_000}
    out = estimate_execution_cost(book, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"


def test_lesson19_rejects_future_or_unavailable_book_snapshot():
    book = _book()
    book["available_at_ms"] = NOW + 1
    out = estimate_execution_cost(
        book, observed_at_ms=NOW, policy=_execution_policy()
    )
    assert out["status"] == "invalid_data"


def test_lesson19_marks_cost_above_configured_limit_without_faking_missing_data():
    policy = {**_execution_policy(), "max_round_trip_cost_bps": 100.0}
    out = estimate_execution_cost(_book(), observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert out["round_trip_within_policy"] is False
    assert out["execution_gate"] == "exceeds_configured_cost"
    assert out["stance"] == "contradicts"


def test_extended_runner_exposes_all_four_lessons_read_only():
    out = run_lessons_16_to_19({}, observed_at_ms=NOW)
    assert set(out["lessons"]) == {"16", "17", "18", "19"}
    assert out["mode"] == "SHADOW_ONLY"
    assert out["real_orders_enabled"] is False
    assert all(item["score"] is None for item in out["lessons"].values())
    assert all(item["status"] == "not_evaluated" for item in out["lessons"].values())
    assert all(item["reason"] == "source_payload_not_supplied"
               for item in out["lessons"].values())


def test_full_pipeline_wires_lessons_16_to_19_into_lesson20_consensus():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    out = run_full_genesis_evidence({
        "observed_at_ms": NOW,
        "candidate_id": "candidate-20",
        "foundation_payload": {},
        "context_payload": {},
        "advanced_payload": {},
        "extended_payload": {
            "news_payload": {
                "events": [], "feed_metadata": _feed(), "feed_complete": True,
                "max_age_ms": 5_000,
            },
            "sentiment_payload": {
                "observations": _sentiment_observations(),
                "feed_metadata": _feed(), "feed_complete": True,
                "policy": _sentiment_policy(),
            },
            "supply_payload": {
                "events": [], "feed_metadata": _feed(),
                "schedule_complete": True, "policy": _supply_policy(),
            },
            "execution_payload": {
                "book_snapshot": _book(), "policy": _execution_policy(),
            },
        },
    })
    statuses = out["consensus"]["lesson_statuses"]
    assert statuses["16"]["status"] == "available"
    assert statuses["17"]["status"] == "available"
    assert statuses["18"]["status"] == "available"
    assert statuses["19"]["status"] == "available"
    assert out["lesson_20_final_coordination"] is out["consensus"]
    assert out["consensus"]["coverage"]["required_lessons"] == 28
    assert out["lesson_25_final_coordination"] == out["consensus"]
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["mode"] == "SHADOW_ONLY"
    assert out["real_orders_enabled"] is False

def test_lesson19_rejects_orderbook_level_quote_notional_overflow():
    book = _book()
    book["bids"] = [{"price": 9e199, "quantity_base": 1e200}]
    book["asks"] = [{"price": 1e200, "quantity_base": 1e200}]
    out = estimate_execution_cost(
        book, observed_at_ms=NOW, policy=_execution_policy(),
    )
    assert out["status"] == "partial"
    assert out["execution_gate"] == "blocked_insufficient_or_invalid_depth"
    assert out["buy_depth_status"] == "invalid_book"
    assert out["sell_depth_status"] == "invalid_book"



def test_lesson16_rejects_same_source_relabelled_as_independent_group():
    event = {
        "event_id": "exploit-duplicate", "source_id": "wire-a",
        "source_group": "group-a", "asset_ids": ["BTC"],
        "category": "security_incident", "impact_direction": "bearish",
        "severity": 5, "published_at_ms": NOW - 1_000,
        "available_at_ms": NOW - 900, "event_time_ms": NOW - 800,
    }
    relabelled = {**event, "source_group": "group-b"}
    out = analyze_news_event_risk(
        [event, relabelled], observed_at_ms=NOW,
        feed_metadata=_feed(), feed_complete=True, max_age_ms=5_000,
    )
    assert out["status"] == "partial"
    assert out["rejected"]["conflicting_source_group"] == 1
    assert out["events"] == []
    assert out["event_count"] == 0
    assert out["corroborated_event_ids"] == []
    assert out["source_ids"] == ["aggregator-feed-v1"]


def test_lesson17_rejects_same_provider_counted_as_two_independent_groups():
    observation = {
        "observation_id": "single-provider-a", "asset_id": "BTC",
        "source_id": "single-provider", "source_group": "group-a",
        "observed_at_ms": NOW - 1_000, "available_at_ms": NOW - 900,
        "sentiment_score": 0.8, "sample_count": 100,
        "unique_author_count": 60, "bot_fraction": 0.05,
        "event_ids": [],
    }
    relabelled = {
        **observation, "observation_id": "single-provider-b",
        "source_group": "group-b",
    }
    out = analyze_crowd_sentiment(
        [observation, relabelled], observed_at_ms=NOW,
        feed_metadata=_feed(), feed_complete=True, policy=_sentiment_policy(),
    )
    summary = out["asset_summaries"]["BTC"]
    assert out["status"] == "partial"
    assert out["rejected"]["conflicting_source_group"] == 1
    assert summary["source_group_count"] == 0
    assert summary["source_provenance_conflict"] is True
    assert summary["status"] == "partial"
    assert summary["stance"] == "unknown"
    assert "social-a-provider" not in out["source_ids"]
    assert out["source_ids"] == ["aggregator-feed-v1"]


def test_lesson17_does_not_sum_overlapping_authors_across_independent_sources():
    rows = _sentiment_observations()
    rows[0]["unique_author_count"] = 30
    rows[1]["unique_author_count"] = 30
    policy = _sentiment_policy()
    policy["min_unique_authors"] = 50
    out = analyze_crowd_sentiment(
        rows, observed_at_ms=NOW, feed_metadata=_feed(),
        feed_complete=True, policy=policy,
    )
    summary = out["asset_summaries"]["BTC"]
    assert summary["reported_source_unique_author_count_sum"] == 60
    assert summary["conservative_unique_author_count_lower_bound"] == 30
    assert summary["status"] == "partial"
    assert summary["stance"] == "unknown"


def test_lesson19_requires_expected_instrument_and_quote_identity():
    for missing_key in ("expected_instrument_id", "expected_quote_currency"):
        policy = _execution_policy()
        policy.pop(missing_key)
        out = estimate_execution_cost(
            _book(), observed_at_ms=NOW, policy=policy,
        )
        assert out["status"] == "invalid_request"
        assert out["reason"] == "explicit_notional_cost_and_market_identity_policy_required"
        assert out["score"] is None
        assert out["stance"] == "unknown"



def test_lesson16_canonicalizes_asset_ids_before_event_corroboration():
    base = {
        "event_id": "same-market-event", "asset_ids": ["BTC", "ETH"],
        "category": "macro_rate_decision", "impact_direction": "unknown",
        "severity": 5, "published_at_ms": NOW - 1_000,
        "available_at_ms": NOW - 900, "event_time_ms": NOW + 3_600_000,
    }
    events = [
        {**base, "source_id": "wire-a", "source_group": "group-a"},
        {**base, "source_id": "wire-b", "source_group": "group-b",
         "asset_ids": ["ETH", "BTC", "BTC"]},
    ]
    out = analyze_news_event_risk(
        events, observed_at_ms=NOW, feed_metadata=_feed(),
        feed_complete=True, max_age_ms=5_000,
    )
    assert out["status"] == "available"
    assert out["event_count"] == 1
    assert out["corroborated_event_ids"] == ["same-market-event"]
    assert out["assets"] == {
        "BTC": ["same-market-event"], "ETH": ["same-market-event"],
    }


def test_lesson17_canonicalizes_event_links_before_duplicate_id_check():
    rows = _sentiment_observations()
    rows[0]["event_ids"] = ["headline-1", "headline-2"]
    duplicate = {
        **rows[0], "event_ids": ["headline-2", "headline-1", "headline-1"],
    }
    rows.append(duplicate)
    out = analyze_crowd_sentiment(
        rows, observed_at_ms=NOW, feed_metadata=_feed(),
        feed_complete=True, policy=_sentiment_policy(),
    )
    assert out["status"] == "available"
    assert out["rejected"]["duplicate_conflict"] == 0
    assert out["asset_summaries"]["BTC"]["observation_ids"].count("social-a") == 1
    assert out["event_ids"] == ["headline-1", "headline-2"]


def test_lesson19_rejects_book_not_bound_to_expected_instrument_or_quote():
    for key, value in (
        ("expected_instrument_id", "ETH-USDT"),
        ("expected_quote_currency", "USDC"),
    ):
        policy = {**_execution_policy(), key: value}
        out = estimate_execution_cost(
            _book(), observed_at_ms=NOW, policy=policy,
        )
        assert out["status"] == "invalid_data"
        assert out["reason"] == "book_identity_or_point_in_time_metadata_invalid"
        assert out["score"] is None
        assert out["stance"] == "unknown"


def test_lesson16_removes_previously_corroborated_event_after_source_group_conflict():
    event = {
        "event_id": "corroborated-then-conflicted",
        "asset_ids": ["BTC"], "category": "security_incident",
        "impact_direction": "bearish", "severity": 5,
        "published_at_ms": NOW - 1_000, "available_at_ms": NOW - 900,
        "event_time_ms": NOW - 800,
    }
    rows = [
        {**event, "source_id": "wire-a", "source_group": "group-a"},
        {**event, "source_id": "wire-b", "source_group": "group-b"},
        {**event, "source_id": "wire-a", "source_group": "forged-group"},
    ]
    out = analyze_news_event_risk(
        rows, observed_at_ms=NOW, feed_metadata=_feed(),
        feed_complete=True, max_age_ms=5_000,
    )
    assert out["status"] == "partial"
    assert out["event_count"] == 0
    assert out["corroborated_event_ids"] == []


def test_lesson17_source_group_conflict_abstains_even_with_other_valid_groups():
    rows = _sentiment_observations()
    third = {
        **rows[1], "observation_id": "social-c", "source_id": "social-c-provider",
        "source_group": "social-c", "sentiment_score": 0.7,
        "sample_count": 70, "unique_author_count": 50,
    }
    conflict = {
        **rows[0], "observation_id": "social-a-conflict",
        "source_group": "forged-social-a-group",
    }
    out = analyze_crowd_sentiment(
        [*rows, third, conflict], observed_at_ms=NOW,
        feed_metadata=_feed(), feed_complete=True, policy=_sentiment_policy(),
    )
    summary = out["asset_summaries"]["BTC"]
    assert out["status"] == "partial"
    assert summary["source_group_count"] == 2
    assert summary["source_provenance_conflict"] is True
    assert summary["status"] == "partial"
    assert summary["stance"] == "unknown"
    assert "social-a-provider" not in out["source_ids"]
    assert {"aggregator-feed-v1", "social-b-provider", "social-c-provider"} <= set(out["source_ids"])
