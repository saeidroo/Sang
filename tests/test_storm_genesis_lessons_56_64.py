from backend.learning.storm_genesis_lessons_56_60 import (
    audit_news_articles, map_news_assets, cluster_syndicated_articles,
    measure_closed_bar_news_reaction, coordinate_lessons_1_to_59,
    run_lessons_56_to_60,
)
from backend.learning.storm_genesis_lessons_61_64 import (
    audit_news_feed_health, audit_article_lifecycle,
    build_point_in_time_news_snapshot, bridge_news_to_genesis,
    build_news_panel_context, run_lessons_61_to_64,
)

NOW = 1_800_000_000_000


def _feed_meta():
    return {
        "coindesk_rss": {"source_id": "coindesk_rss", "source_group": "coindesk",
                         "status": "fresh", "cache_state": "fresh", "provider_fetch_success": True,
                         "observed_at_ms": NOW-1000, "available_at_ms": NOW-900},
        "cointelegraph_rss": {"source_id": "cointelegraph_rss", "source_group": "cointelegraph",
                              "status": "cache_hit", "cache_state": "cache_hit", "provider_fetch_success": True,
                              "observed_at_ms": NOW-1000, "available_at_ms": NOW-900},
        "macro_calendar": {"source_id": "forex_factory_calendar", "source_group": "forex_factory",
                            "status": "fresh", "cache_state": "fresh", "provider_fetch_success": True,
                            "observed_at_ms": NOW-1000, "available_at_ms": NOW-900},
    }


def _article(source="CoinDesk", title="Bitcoin institutional market update", url="https://www.coindesk.com/markets/bitcoin-update/?utm_source=x"):
    from datetime import datetime, timezone
    published = datetime.fromtimestamp((NOW-60_000)/1000, timezone.utc).isoformat()
    return {"source": source, "title": title, "url": url, "published_at": published}


def test_lesson56_builds_stable_provider_bound_article_identity_and_rejects_bad_hosts():
    row = _article()
    out = audit_news_articles([row], observed_at_ms=NOW, feed_metadata=_feed_meta(),
                              policy={"max_age_ms": 300_000, "max_future_skew_ms": 1000})
    assert out["status"] == "available"
    assert out["articles"][0]["url"] == "https://www.coindesk.com/markets/bitcoin-update"
    assert out["articles"][0]["evidence_id"].startswith("article:")
    bad = {**row, "url": "https://example.com/forged"}
    rejected = audit_news_articles([bad], observed_at_ms=NOW, feed_metadata=_feed_meta(),
                                   policy={"max_age_ms": 300_000, "max_future_skew_ms": 1000})
    assert rejected["status"] == "partial"
    assert rejected["rejected"]["bad_url"] == 1


def test_lesson57_uses_explicit_alias_registry_only():
    rows = [{"article_id": "a1", "title": "Bitcoin rises", "evidence_id": "e1", "source_id": "rss"},
            {"article_id": "a2", "title": "Ethereum outlook", "evidence_id": "e2", "source_id": "rss"}]
    out = map_news_assets(rows, target_asset="BTCUSDT", alias_registry={"BTCUSDT": ["Bitcoin", "BTC"]},
                          observed_at_ms=NOW)
    assert out["mappings"][0]["scope"] == "asset_specific"
    assert out["mappings"][1]["scope"] == "unresolved_or_market_wide"
    assert out["directional_vote"] is False


def test_lesson58_clusters_syndicated_duplicates_without_multiplying_events():
    rows = [
        {"article_id": "a1", "title": "Bitcoin ETF approval reported by regulator", "url": "https://www.coindesk.com/a",
         "published_at_ms": NOW-1000, "source_id": "cd", "source_group": "coindesk", "evidence_id": "e1"},
        {"article_id": "a2", "title": "Bitcoin ETF approval reported by regulator", "url": "https://cointelegraph.com/b",
         "published_at_ms": NOW-900, "source_id": "ct", "source_group": "cointelegraph", "evidence_id": "e2"},
    ]
    out = cluster_syndicated_articles(rows, observed_at_ms=NOW,
                                      policy={"title_similarity_threshold": 0.9, "max_publication_skew_ms": 10_000})
    assert out["unique_story_count"] == 1
    assert out["clusters"][0]["syndicated_across_sources"] is True
    assert out["clusters"][0]["independent_event_count"] == 1


def test_lesson59_measures_only_closed_bars_and_makes_no_causal_claim():
    article = {"article_id": "a1", "published_at_ms": NOW-2000}
    bars = [
        {"instrument_id": "BTCUSDT", "close_time_ms": NOW-2000, "available_at_ms": NOW-1900, "close": 100,
         "source_id": "binance", "evidence_id": "c1", "is_closed": True},
        {"instrument_id": "BTCUSDT", "close_time_ms": NOW-1000, "available_at_ms": NOW-900, "close": 101,
         "source_id": "binance", "evidence_id": "c2", "is_closed": False},
        {"instrument_id": "BTCUSDT", "close_time_ms": NOW-1000, "available_at_ms": NOW-900, "close": 102,
         "source_id": "binance", "evidence_id": "c3", "is_closed": True},
    ]
    out = measure_closed_bar_news_reaction([article], bars, observed_at_ms=NOW,
                                           policy={"instrument_id": "BTCUSDT", "interval_ms": 1000,
                                                   "reaction_window_ms": 1000, "max_boundary_distance_ms": 1000})
    assert out["status"] == "available"
    assert abs(out["article_reactions"][0]["reaction_window_return_pct"] - 2.0) < 1e-9
    assert out["causal_impact_established"] is False



def test_lesson60_rejects_wrapper_result_timestamp_disagreement():
    results = {str(i): {"status": "available", "observed_at_ms": NOW-100,
                        "available_at_ms": NOW-50, "source_id": f"s{i}",
                        "evidence_ids": [f"e{i}"]} for i in range(1, 60)}
    for lesson in (31, 36, 41, 43, 44):
        results[str(lesson)]["candidate_side"] = "long"
        results[str(lesson)]["instrument_id"] = "BTCUSDT"
    results["55"]["audit_ready"] = True
    results["12"] = {
        "result": {"status": "available", "observed_at_ms": NOW-100,
                   "available_at_ms": NOW-50, "source_id": "s12",
                   "evidence_ids": ["e12"]},
        "status": "available", "observed_at_ms": NOW-90,
        "available_at_ms": NOW-50, "source_id": "s12",
        "evidence_ids": ["e12"],
    }
    out = coordinate_lessons_1_to_59(results, observed_at_ms=NOW)
    assert out["audit_ready"] is False
    assert 12 in out["invalid_lessons"]


def test_lesson60_rejects_wrapper_result_availability_time_disagreement():
    results = {str(i): {"status": "available", "observed_at_ms": NOW-100,
                        "available_at_ms": NOW-50, "source_id": f"s{i}",
                        "evidence_ids": [f"e{i}"]} for i in range(1, 60)}
    for lesson in (31, 36, 41, 43, 44):
        results[str(lesson)]["candidate_side"] = "long"
        results[str(lesson)]["instrument_id"] = "BTCUSDT"
    results["55"]["audit_ready"] = True
    results["12"] = {
        "result": {"status": "available", "observed_at_ms": NOW-100,
                   "available_at_ms": NOW-50, "source_id": "s12",
                   "evidence_ids": ["e12"]},
        "status": "available", "observed_at_ms": NOW-100,
        "available_at_ms": NOW-40, "source_id": "s12",
        "evidence_ids": ["e12"],
    }
    out = coordinate_lessons_1_to_59(results, observed_at_ms=NOW)
    assert out["audit_ready"] is False
    assert 12 in out["invalid_lessons"]


def test_lesson60_requires_complete_stage_and_lesson55_ready():
    results = {str(i): {"status": "available", "observed_at_ms": NOW-100,
                        "available_at_ms": NOW-50, "source_id": f"s{i}",
                        "evidence_ids": [f"e{i}"]} for i in range(1, 60)}
    for lesson in (31, 36, 41, 43, 44):
        results[str(lesson)]["candidate_side"] = "long"
        results[str(lesson)]["instrument_id"] = "BTCUSDT"
    results["55"]["audit_ready"] = True
    out = coordinate_lessons_1_to_59(results, observed_at_ms=NOW)
    assert out["audit_ready"] is True
    assert out["independent_vote"] is False
    results["55"]["audit_ready"] = False
    assert coordinate_lessons_1_to_59(results, observed_at_ms=NOW)["audit_ready"] is False


def test_lesson61_rejects_stale_fallback_even_when_cache_contains_data():
    feeds = _feed_meta()
    feeds["cointelegraph_rss"]["cache_state"] = "stale_fallback"
    feeds["cointelegraph_rss"]["stale_fallback"] = True
    out = audit_news_feed_health(feeds, observed_at_ms=NOW, policy={"max_age_ms": 300_000})
    assert out["status"] == "partial"
    assert "cointelegraph_rss" in out["missing_or_unhealthy_feeds"]


def test_lesson62_does_not_claim_no_corrections_when_provider_omits_lifecycle_fields():
    out = audit_article_lifecycle([{"article_id": "a1", "source_id": "rss"}], observed_at_ms=NOW)
    assert out["status"] == "partial"
    assert out["correction_metadata_supported"] is False


def test_lesson62_accepts_explicit_correction_and_retraction_lineage():
    rows = [{"article_id": "old", "lifecycle_status": "published", "source_id": "rss"},
            {"article_id": "new", "lifecycle_status": "corrected", "supersedes_article_id": "old",
             "updated_at_ms": NOW-100, "source_id": "rss"}]
    out = audit_article_lifecycle(rows, observed_at_ms=NOW)
    assert out["status"] == "available"
    assert next(x for x in out["articles"] if x["article_id"] == "new")["supersedes_article_id"] == "old"


def _news_alert():
    article = {"article_id": "article:a1", "event_id": "article:a1", "source": "CoinDesk",
               "source_id": "coindesk_rss", "source_group": "coindesk",
               "url": "https://www.coindesk.com/markets/bitcoin-update", "title": "Bitcoin market update",
               "published_at_ms": NOW-60_000, "observed_at_ms": NOW-1000,
               "available_at_ms": NOW-900, "evidence_id": "article:a1",
               "lifecycle_status": "published"}
    return {"asset": "BTC", "block_trading": False, "alert_text": None,
            "genesis_news_feed": {"schema_version": "storm-genesis-news-feed-v1", "symbol": "BTCUSDT",
                                  "snapshot_at_ms": NOW-1000, "available_at_ms": NOW-900,
                                  "coverage_complete": True, "articles": [article],
                                  "asset_alias_registry": {"BTCUSDT": ["BTC", "Bitcoin"]},
                                  "macro_events": [], "feeds": _feed_meta()}}


def test_lesson64_bridges_actual_news_payload_without_inventing_sentiment_or_trade_approval():
    out = bridge_news_to_genesis(_news_alert(), observed_at_ms=NOW)
    assert out["news_packet_ready"] is True
    assert out["bridge_ready"] is False
    assert out["full_curriculum_ready"] is False
    assert out["rss_sentiment_inferred"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["operational_news_block_trading"] is False




def test_lesson64_excludes_superseded_and_retracted_articles_from_packet():
    alert = _news_alert()
    old_article = alert["genesis_news_feed"]["articles"][0]
    old_article["article_id"] = "old-article"
    old_article["event_id"] = "old-article"
    old_article["evidence_id"] = "old-article"
    old_article["lifecycle_status"] = "published"
    corrected = dict(old_article)
    corrected.update({
        "article_id":"corrected-article", "event_id":"corrected-article",
        "evidence_id":"corrected-article", "title":"Corrected Bitcoin market update",
        "url":"https://www.coindesk.com/markets/bitcoin-corrected-update",
        "lifecycle_status":"corrected", "supersedes_article_id":"old-article",
        "updated_at_ms":NOW-100,
    })
    retracted_target = dict(old_article)
    retracted_target.update({
        "article_id":"target-to-retract", "event_id":"target-to-retract",
        "evidence_id":"target-to-retract", "title":"Bitcoin report later retracted",
        "url":"https://www.coindesk.com/markets/bitcoin-report-retracted",
        "lifecycle_status":"published",
    })
    retraction_notice = dict(old_article)
    retraction_notice.update({
        "article_id":"retraction-notice", "event_id":"retraction-notice",
        "evidence_id":"retraction-notice", "title":"Retraction notice",
        "url":"https://www.coindesk.com/markets/bitcoin-retraction-notice",
        "lifecycle_status":"retracted", "retracts_article_id":"target-to-retract",
        "updated_at_ms":NOW-50,
    })
    alert["genesis_news_feed"]["articles"] = [
        old_article, corrected, retracted_target, retraction_notice,
    ]
    out = bridge_news_to_genesis(alert, observed_at_ms=NOW)
    packet = out["news_packet"]
    ids = {x["article_id"] for x in packet["articles"]}
    assert "old-article" not in ids
    assert "target-to-retract" not in ids
    assert "retraction-notice" not in ids
    assert "corrected-article" in ids
    assert packet["lifecycle_coverage_complete"] is True
    assert set(packet["lifecycle_excluded_article_ids"]) == {
        "old-article", "target-to-retract", "retraction-notice",
    }

def test_lesson64_marks_packet_not_ready_when_lifecycle_metadata_is_missing():
    alert = _news_alert()
    alert["genesis_news_feed"]["articles"][0].pop("lifecycle_status")
    out = bridge_news_to_genesis(alert, observed_at_ms=NOW)
    assert out["lesson_62_lifecycle"]["status"] == "partial"
    assert out["news_packet_ready"] is False
    assert out["bridge_ready"] is False
    assert out["genesis_score"] is None

def test_news_panel_context_shows_news_package_but_never_claims_full_curriculum_ready():
    out = build_news_panel_context(_news_alert(), observed_at_ms=NOW)
    assert out["news_packet_ready"] is True
    assert out["full_curriculum_ready"] is False
    assert out["bridge_ready"] is False
    assert out["scope"] == "NEWS_PANEL_ONLY"


def test_lesson64_rejects_missing_feed_or_lookahead_information():
    alert = _news_alert()
    alert["genesis_news_feed"]["articles"][0]["available_at_ms"] = NOW+1
    out = bridge_news_to_genesis(alert, observed_at_ms=NOW)
    assert out["news_packet_ready"] is False
    assert out["lesson_63_point_in_time_snapshot"]["no_lookahead_verified"] is False


def test_runner_keeps_l56_to_l64_shadow_only_and_abstains_on_missing_real_payload():
    first = run_lessons_56_to_60({}, observed_at_ms=NOW)
    second = run_lessons_61_to_64({}, observed_at_ms=NOW)
    assert first["status"] == "shadow_only"
    assert first["audit_ready"] is False
    assert second["status"] == "shadow_only"
    assert second["bridge_ready"] is False
    assert second["genesis_score"] is None
    assert second["verdict"] == "UNKNOWN"
    assert second["real_orders_enabled"] is False


def test_full_pipeline_exposes_l56_to_l64_and_keeps_unknown_safe_state():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence
    result = run_full_genesis_evidence({"observed_at_ms": NOW, "news_alert": _news_alert()})
    assert set(result["lesson_56_to_59"]) == {"56", "57", "58", "59"}
    # Verify the real /api/news/impact contract reaches the article and asset
    # mapping stages; only the reaction lesson abstains because no closed bars
    # were supplied by the caller.
    assert result["lesson_56_to_59"]["56"]["status"] == "available"
    assert result["lesson_56_to_59"]["57"]["status"] == "available"
    assert result["lesson_56_to_59"]["58"]["status"] == "available"
    assert result["lesson_56_to_59"]["59"]["status"] == "invalid_request"
    assert result["lesson_60_stage_audit"].get("lesson") == 60
    assert set(result["lesson_61_to_63"]) == {"61", "62", "63"}
    assert result["lesson_64_news_bridge"]["lesson"] == 64
    assert result["lesson_64_news_packet_ready"] is True
    assert result["lesson_64_bridge_ready"] is False
    assert result["lesson_64_full_curriculum_ready"] is False
    assert result["genesis_score"] is None
    assert result["verdict"] == "UNKNOWN"
    assert result["real_orders_enabled"] is False


def test_lesson60_rolls_up_new_directional_lessons_41_43_44_without_voting_itself():
    from backend.learning.storm_genesis_lessons_56_60 import coordinate_lessons_1_to_59
    results = {
        str(i): {"status": "available", "observed_at_ms": NOW-100,
                 "available_at_ms": NOW-50, "source_id": f"source-{i}",
                 "evidence_ids": [f"evidence-{i}"]}
        for i in range(1, 60)
    }
    results["40"] = {
        "status": "available",
        "observed_at_ms": NOW-100, "available_at_ms": NOW-50,
        "source_id": "lesson40-coordinator",
        "evidence_ids": ["lesson40:final-audit"],
        "result": {
            "status": "available", "vote_ready": True,
            "observed_at_ms": NOW-100, "available_at_ms": NOW-50,
            "source_id": "lesson40-coordinator",
            "evidence_ids": ["lesson40:final-audit"],
            "domain_votes": {
                "price_action": {"vote": "supports", "supports": [2], "contradicts": [], "neutral": [], "unknown": []},
                "derivatives": {"vote": "supports", "supports": [9], "contradicts": [], "neutral": [], "unknown": []},
            },
        },
    }
    for lesson in (31, 36, 41, 43, 44):
        results[str(lesson)]["candidate_side"] = "long"
        results[str(lesson)]["instrument_id"] = "BTCUSDT"
    for lesson in (41, 43, 44):
        results[str(lesson)]["stance"] = "supports"
    results["55"]["audit_ready"] = True
    out = coordinate_lessons_1_to_59(results, observed_at_ms=NOW)
    assert out["audit_ready"] is True
    assert out["vote_ready"] is True
    assert out["consensus_vote"] == "SUPPORTS_EVIDENCE"
    assert out["domain_votes"]["liquidation_pressure"]["supports"] == [41]
    assert out["domain_votes"]["order_book_pressure"]["supports"] == [43]
    assert out["domain_votes"]["aggressor_flow"]["supports"] == [44]
    assert out["ballot_lesson_ids"] == [2, 9, 41, 43, 44]
    assert out["consensus_semantics"] == "candidate_evidence_support_not_bullish_bearish_or_trade_approval"
    assert out["ballot_semantics"] == "candidate_evidence_support_or_contradiction_not_a_long_short_market_direction"
    assert out["directional_domain_vote_count_is_legacy_alias"] is True
    assert out["independent_vote"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_lesson60_cross_domain_conflict_forces_abstention_and_derived_l48_is_not_a_vote():
    from backend.learning.storm_genesis_lessons_56_60 import coordinate_lessons_1_to_59
    results = {
        str(i): {"status": "available", "observed_at_ms": NOW-100,
                 "available_at_ms": NOW-50, "source_id": f"source-{i}",
                 "evidence_ids": [f"evidence-{i}"]}
        for i in range(1, 60)
    }
    results["40"] = {
        "status": "available", "observed_at_ms": NOW-100,
        "available_at_ms": NOW-50, "source_id": "l40", "evidence_ids": ["l40:e"],
        "result": {"status": "available", "vote_ready": True,
                   "observed_at_ms": NOW-100, "available_at_ms": NOW-50,
                   "source_id": "l40", "evidence_ids": ["l40:e"],
                   "domain_votes": {
                       "price_action": {"vote": "supports", "supports": [2], "contradicts": [], "neutral": [], "unknown": []},
                       "derivatives": {"vote": "supports", "supports": [9], "contradicts": [], "neutral": [], "unknown": []},
                   }},
    }
    for lesson in (31, 36, 41, 43, 44):
        results[str(lesson)]["candidate_side"] = "long"
        results[str(lesson)]["instrument_id"] = "BTCUSDT"
    results["41"]["stance"] = "contradicts"
    results["43"]["stance"] = "supports"
    results["44"]["stance"] = "supports"
    results["48"]["stance"] = "supports"  # derived L48 must not create a new vote domain
    results["55"]["audit_ready"] = True
    out = coordinate_lessons_1_to_59(results, observed_at_ms=NOW)
    assert out["audit_ready"] is True
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert "lesson_48" not in out["voting_scope"]
    assert out["genesis_score"] is None


def test_lesson56_rejects_conflicting_article_observed_timestamp():
    row = _article()
    row.update({"source_id": "coindesk_rss", "observed_at_ms": NOW-200,
                "available_at_ms": NOW-100})
    out = audit_news_articles([row], observed_at_ms=NOW, feed_metadata=_feed_meta(),
                              policy={"max_age_ms": 300_000, "max_future_skew_ms": 1000})
    assert out["status"] == "partial"
    assert out["accepted_count"] == 0
    assert out["rejected"]["future_or_stale"] == 1


def test_lesson62_requires_lifecycle_coverage_for_every_article():
    rows = [
        {"article_id": "old", "lifecycle_status": "published", "source_id": "rss"},
        {"article_id": "new", "source_id": "rss"},
    ]
    out = audit_article_lifecycle(rows, observed_at_ms=NOW)
    assert out["status"] == "partial"
    assert out["correction_metadata_supported"] is True
    assert out["lifecycle_coverage_complete"] is False
    assert out["articles_missing_lifecycle_metadata"] == ["new"]


def test_lesson64_exposes_invalid_upstream_lesson_reasons():
    upstream = {}
    for lesson in range(1, 64):
        upstream[str(lesson)] = {
            "status": "available", "observed_at_ms": NOW-100,
            "available_at_ms": NOW-50, "source_id": f"s{lesson}",
            "evidence_ids": [f"e{lesson}"],
        }
    upstream["60"]["result"] = {"audit_ready": True}
    upstream["60"]["audit_ready"] = True
    upstream["12"]["status"] = "partial"
    out = bridge_news_to_genesis(_news_alert(), observed_at_ms=NOW,
                                 lesson_results_1_to_63=upstream)
    assert out["full_curriculum_ready"] is False
    assert 12 in out["invalid_upstream_lessons"]
    assert "UPSTREAM_LESSONS_1_TO_63_INVALID" in out["reason_codes"]

def test_lesson59_rejects_closed_bars_for_another_instrument():
    article = {"article_id": "a1", "published_at_ms": NOW-2000}
    bars = [
        {"instrument_id":"ETHUSDT", "close_time_ms":NOW-2000, "available_at_ms":NOW-1900,
         "close":100, "source_id":"binance", "evidence_id":"eth-c1", "is_closed":True},
        {"instrument_id":"ETHUSDT", "close_time_ms":NOW-1000, "available_at_ms":NOW-900,
         "close":102, "source_id":"binance", "evidence_id":"eth-c2", "is_closed":True},
    ]
    out = measure_closed_bar_news_reaction(
        [article], bars, observed_at_ms=NOW,
        policy={"instrument_id":"BTCUSDT", "interval_ms":1000,
                "reaction_window_ms":1000, "max_boundary_distance_ms":1000},
    )
    assert out["status"] == "invalid_data"
    assert out.get("article_reactions", []) == []

def test_lesson59_runner_uses_only_asset_mapped_headlines():
    from datetime import datetime, timezone
    from_ms = NOW-60_000
    published = datetime.fromtimestamp(from_ms/1000, timezone.utc).isoformat()
    articles = [
        {"source":"CoinDesk","title":"Bitcoin spot market update","url":"https://www.coindesk.com/markets/btc",
         "published_at":published},
        {"source":"CoinTelegraph","title":"Ethereum spot market update","url":"https://cointelegraph.com/news/eth",
         "published_at":published},
    ]
    bars = [
        {"instrument_id":"BTCUSDT","close_time_ms":NOW-61_000,"available_at_ms":NOW-60_900,
         "close":100,"source_id":"binance","evidence_id":"btc-before","is_closed":True},
        {"instrument_id":"BTCUSDT","close_time_ms":NOW-60_000,"available_at_ms":NOW-59_900,
         "close":100,"source_id":"binance","evidence_id":"btc-mid","is_closed":True},
        {"instrument_id":"BTCUSDT","close_time_ms":NOW-59_000,"available_at_ms":NOW-58_900,
         "close":102,"source_id":"binance","evidence_id":"btc-after","is_closed":True},
    ]
    out = run_lessons_56_to_60({
        "articles":articles, "feed_metadata":_feed_meta(),
        "article_policy":{"max_age_ms":120_000,"max_future_skew_ms":5_000},
        "target_asset":"BTCUSDT", "asset_alias_registry":{"BTCUSDT":["Bitcoin","BTC"]},
        "syndication_policy":{"title_similarity_threshold":0.9,"max_publication_skew_ms":10_000},
        "closed_bars":bars,
        "reaction_policy":{"instrument_id":"BTCUSDT","interval_ms":1000,
                           "reaction_window_ms":1000,"max_boundary_distance_ms":1000},
    }, observed_at_ms=NOW)
    reactions = out["lessons"]["59"]["article_reactions"]
    assert len(reactions) == 1
    assert abs(reactions[0]["reaction_window_return_pct"] - 2.0) < 1e-9

def test_lesson60_abstains_when_side_aware_lessons_disagree_on_candidate_side():
    results = {
        str(i): {"status":"available", "observed_at_ms":NOW-100,
                 "available_at_ms":NOW-50, "source_id":f"source-{i}",
                 "evidence_ids":[f"evidence-{i}"]}
        for i in range(1, 60)
    }
    results["40"] = {
        "status":"available", "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
        "source_id":"lesson40", "evidence_ids":["lesson40:e"],
        "result":{"status":"available", "vote_ready":True,
                  "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
                  "source_id":"lesson40", "evidence_ids":["lesson40:e"],
                  "domain_votes":{
                      "price_action":{"vote":"supports","supports":[2],"contradicts":[],"neutral":[],"unknown":[]},
                      "derivatives":{"vote":"supports","supports":[9],"contradicts":[],"neutral":[],"unknown":[]},
                  }},
    }
    for lesson in (31, 36, 41, 43, 44):
        results[str(lesson)]["candidate_side"] = "long"
        results[str(lesson)]["instrument_id"] = "BTCUSDT"
    results["44"]["candidate_side"] = "short"
    results["55"]["audit_ready"] = True
    out = coordinate_lessons_1_to_59(results, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["candidate_side"] is None
    assert "CANDIDATE_SIDE_MISMATCH_ACROSS_LESSONS" in out["reason_codes"]


def test_lesson60_requires_candidate_side_identity_for_every_side_aware_lesson():
    results = {
        str(i): {"status":"available", "observed_at_ms":NOW-100,
                 "available_at_ms":NOW-50, "source_id":f"source-{i}",
                 "evidence_ids":[f"evidence-{i}"]}
        for i in range(1, 60)
    }
    results["40"] = {
        "status":"available", "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
        "source_id":"lesson40", "evidence_ids":["lesson40:e"],
        "result":{"status":"available", "vote_ready":True,
                  "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
                  "source_id":"lesson40", "evidence_ids":["lesson40:e"],
                  "domain_votes":{
                      "price_action":{"vote":"supports","supports":[2],"contradicts":[],"neutral":[],"unknown":[]},
                      "derivatives":{"vote":"supports","supports":[9],"contradicts":[],"neutral":[],"unknown":[]},
                  }},
    }
    for lesson in (31, 36, 41, 43):
        results[str(lesson)]["candidate_side"] = "long"
        results[str(lesson)]["instrument_id"] = "BTCUSDT"
    results["55"]["audit_ready"] = True
    out = coordinate_lessons_1_to_59(results, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert 44 in out["invalid_candidate_side_lessons"]

def test_lesson60_abstains_when_side_aware_lessons_mix_instruments():
    results = {
        str(i): {"status":"available", "observed_at_ms":NOW-100,
                 "available_at_ms":NOW-50, "source_id":f"source-{i}",
                 "evidence_ids":[f"evidence-{i}"]}
        for i in range(1, 60)
    }
    results["40"] = {
        "status":"available", "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
        "source_id":"lesson40", "evidence_ids":["lesson40:e"],
        "result":{"status":"available", "vote_ready":True,
                  "observed_at_ms":NOW-100, "available_at_ms":NOW-50,
                  "source_id":"lesson40", "evidence_ids":["lesson40:e"],
                  "domain_votes":{
                      "price_action":{"vote":"supports","supports":[2],"contradicts":[],"neutral":[],"unknown":[]},
                      "derivatives":{"vote":"supports","supports":[9],"contradicts":[],"neutral":[],"unknown":[]},
                  }},
    }
    for lesson in (31, 36, 41, 43, 44):
        results[str(lesson)]["candidate_side"] = "long"
        results[str(lesson)]["instrument_id"] = "BTCUSDT"
    results["44"]["instrument_id"] = "ETHUSDT"
    results["55"]["audit_ready"] = True
    out = coordinate_lessons_1_to_59(results, observed_at_ms=NOW)
    assert out["vote_ready"] is False
    assert out["consensus_vote"] == "ABSTAIN"
    assert out["candidate_instrument_id"] is None
    assert "CANDIDATE_INSTRUMENT_MISMATCH_ACROSS_LESSONS" in out["reason_codes"]



def test_lesson60_rejects_malformed_and_duplicate_provenance_lists():
    results = {
        str(i): {"status": "available", "observed_at_ms": NOW-100,
                 "available_at_ms": NOW-50, "source_id": f"s{i}",
                 "evidence_ids": [f"e{i}"]}
        for i in range(1, 60)
    }
    for lesson in (31, 36, 41, 43, 44):
        results[str(lesson)]["candidate_side"] = "long"
        results[str(lesson)]["instrument_id"] = "BTCUSDT"
    results["55"]["audit_ready"] = True
    results["12"]["evidence_ids"] = ["e12", "e12"]
    out = coordinate_lessons_1_to_59(results, observed_at_ms=NOW)
    assert out["audit_ready"] is False
    assert out["invalid_identity_lessons"] == [12]
    assert "LESSON_PROVENANCE_IDENTITY_MALFORMED_OR_DUPLICATED" in out["reason_codes"]

def test_lesson64_rejects_duplicate_or_malformed_upstream_identity_lists():
    upstream = {}
    for lesson in range(1, 64):
        upstream[str(lesson)] = {
            "status": "available", "observed_at_ms": NOW-100,
            "available_at_ms": NOW-50, "source_id": f"s{lesson}",
            "evidence_ids": [f"e{lesson}"],
        }
    upstream["60"]["audit_ready"] = True
    upstream["12"]["evidence_ids"] = ["e12", "e12"]
    out = bridge_news_to_genesis(_news_alert(), observed_at_ms=NOW,
                                 lesson_results_1_to_63=upstream)
    assert out["full_curriculum_ready"] is False
    assert 12 in out["invalid_upstream_lessons"]

    upstream["12"]["evidence_ids"] = ["e12"]
    upstream["13"]["source_ids"] = ["s13", None]
    out = bridge_news_to_genesis(_news_alert(), observed_at_ms=NOW,
                                 lesson_results_1_to_63=upstream)
    assert out["full_curriculum_ready"] is False
    assert 13 in out["invalid_upstream_lessons"]
