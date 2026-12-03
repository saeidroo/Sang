"""Storm Genesis lessons 61-64: news-feed integrity and V23 News bridge.

Consumes the existing TradingSignalAIPro V23.0.334 /api/news/impact payload.
The bridge is metadata-only: it does not infer sentiment or direction from RSS titles.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any

VERSION = "storm-genesis-lessons-61-64-v1"
_REQUIRED_FEEDS = ("coindesk_rss", "cointelegraph_rss", "macro_calendar")


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer() and value > 0:
        return int(value)
    if isinstance(value, str):
        try:
            result = int(value.strip(), 10)
            return result if result > 0 else None
        except (TypeError, ValueError, OverflowError):
            return None
    return None


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _base(lesson: int, status: str, now: int | None) -> dict:
    return {"version": VERSION, "lesson": lesson, "status": status,
            "observed_at_ms": now, "available_at_ms": now,
            "source_id": None, "source_ids": [], "evidence_ids": [], "event_ids": [],
            "score": None, "stance": "unknown", "directional_vote": False,
            "independent_vote": False, "mode": "SHADOW_ONLY", "read_only": True,
            "real_orders_enabled": False, "affects_radar_membership": False,
            "affects_radar_order": False, "affects_radar_rank": False}


def _digest(value: Any) -> str:
    body = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def audit_news_feed_health(
    feeds: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """61: inspect per-provider fetch/cache freshness; cached fallback is not fresh."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(feeds, dict) or not isinstance(policy, dict):
        return {**_base(61, "invalid_request", now), "reason": "feeds_policy_and_time_required"}
    max_age = _int(policy.get("max_age_ms"))
    required = policy.get("required_feed_ids", list(_REQUIRED_FEEDS))
    if max_age is None or not isinstance(required, (list, tuple)) or not required:
        return {**_base(61, "invalid_request", now), "reason": "explicit_feed_freshness_policy_required"}
    checked, bad = {}, []
    for feed_id in required:
        key = _text(feed_id)
        raw = feeds.get(key) if key else None
        if not key or not isinstance(raw, dict):
            if key: bad.append(key)
            continue
        observed, available = _int(raw.get("observed_at_ms")), _int(raw.get("available_at_ms"))
        state = _text(raw.get("cache_state")) or _text(raw.get("status"))
        provider_ok = raw.get("provider_fetch_success") is True
        stale = raw.get("stale_fallback") is True or state == "stale_fallback"
        age = now - observed if observed is not None and observed <= now else None
        valid = (observed is not None and available is not None and observed <= now
                 and available <= now and available >= observed and age is not None
                 and age <= max_age and provider_ok and not stale
                 and state in {"fresh", "cache_hit"})
        checked[key] = {"valid": valid, "cache_state": state,
                         "provider_fetch_success": provider_ok, "stale_fallback": stale,
                         "age_ms": age, "source_id": _text(raw.get("source_id")),
                         "source_group": _text(raw.get("source_group")),
                         "observed_at_ms": observed, "available_at_ms": available,
                         "error_code": _text(raw.get("error_code"))}
        if not valid:
            bad.append(key)
    missing = [str(x) for x in required if str(x) not in checked]
    bad = sorted(set(bad + missing))
    status = "available" if not bad and len(checked) == len(required) else "partial"
    return {**_base(61, status, now), "source_id": "storm_genesis_news_feed_health",
            "source_ids": sorted({v["source_id"] for v in checked.values() if v["source_id"]}),
            "evidence_ids": ["news-feed-health:" + _digest(checked)],
            "required_feeds": [str(x) for x in required], "feed_checks": checked,
            "missing_or_unhealthy_feeds": bad, "max_age_ms": max_age,
            "stale_cache_is_accepted_as_fresh": False}


def audit_article_lifecycle(
    articles: Any, *, observed_at_ms: int,
) -> dict:
    """62: preserve explicit correction/retraction lineage; absence means unknown."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(articles, (list, tuple)):
        return {**_base(62, "invalid_request", now), "reason": "articles_and_time_required"}
    seen: dict[str, dict] = {}
    malformed, conflicts, coverage_missing, duplicate_ids = [], [], [], []
    supported = False
    for row in articles:
        if not isinstance(row, dict):
            malformed.append("non_object_article"); continue
        article_id = _text(row.get("article_id"))
        state = _text(row.get("lifecycle_status"))
        supersedes = _text(row.get("supersedes_article_id"))
        if state or supersedes or row.get("retracts_article_id"):
            supported = True
        if not article_id:
            malformed.append("missing_article_id"); continue
        if state is None and not supersedes and not _text(row.get("retracts_article_id")):
            coverage_missing.append(article_id)
        if state is not None and state not in {"published", "updated", "corrected", "retracted"}:
            malformed.append(article_id); continue
        if state in {"updated", "corrected", "retracted"} and not supersedes and not _text(row.get("retracts_article_id")):
            malformed.append(article_id); continue
        updated_at = _int(row.get("updated_at_ms"))
        if row.get("updated_at_ms") is not None and (updated_at is None or updated_at > now):
            malformed.append("invalid_update_time:" + article_id)
        item = {"article_id": article_id, "lifecycle_status": state or "not_supplied",
                "supersedes_article_id": supersedes,
                "retracts_article_id": _text(row.get("retracts_article_id")),
                "updated_at_ms": updated_at,
                "source_id": _text(row.get("source_id"))}
        previous = seen.get(article_id)
        if previous is not None:
            duplicate_ids.append(article_id)
            if previous != item:
                conflicts.append(article_id)
        seen[article_id] = item
    ids = set(seen)
    for item in seen.values():
        parent = item["supersedes_article_id"] or item["retracts_article_id"]
        if parent and parent not in ids:
            malformed.append("unresolved_lineage:" + item["article_id"])
        visited, current = set(), item["article_id"]
        while current in seen:
            if current in visited:
                malformed.append("cyclic_lineage:" + item["article_id"])
                break
            visited.add(current)
            parent_row = seen[current]
            current = parent_row["supersedes_article_id"] or parent_row["retracts_article_id"]
            if not current:
                break
    if not supported:
        status, reason = "partial", "SOURCE_DOES_NOT_EXPOSE_CORRECTION_OR_RETRACTION_METADATA"
    elif malformed or conflicts or coverage_missing or duplicate_ids:
        status, reason = "partial", "ARTICLE_LIFECYCLE_METADATA_INCOMPLETE_OR_CONFLICTED"
    else:
        status, reason = "available", None
    source_ids = sorted({x["source_id"] for x in seen.values() if x["source_id"]})
    return {**_base(62, status, now), "source_id": "storm_genesis_news_lifecycle_audit",
            "source_ids": source_ids, "evidence_ids": ["news-lifecycle:" + _digest(list(seen.values()))] if seen else [],
            "articles": sorted(seen.values(), key=lambda x: x["article_id"]),
            "correction_metadata_supported": supported,
            "lifecycle_coverage_complete": bool(seen) and not coverage_missing and not malformed and not conflicts and not duplicate_ids,
            "articles_missing_lifecycle_metadata": sorted(set(coverage_missing)),
            "malformed": sorted(set(malformed)),
            "conflicting_article_ids": sorted(set(conflicts)), "duplicate_article_ids": sorted(set(duplicate_ids)), "reason": reason,
            "retracted_articles_are_not_reactivated_by_old_rss_copies": True}


def build_point_in_time_news_snapshot(
    news_feed: Any, *, decision_time_ms: int, policy: dict,
) -> dict:
    """63: freeze the exact information set available no later than decision time."""
    cutoff = _int(decision_time_ms)
    if cutoff is None or not isinstance(news_feed, dict) or not isinstance(policy, dict):
        return {**_base(63, "invalid_request", cutoff), "reason": "news_feed_decision_time_and_policy_required"}
    snapshot_at = _int(news_feed.get("snapshot_at_ms"))
    available_at = _int(news_feed.get("available_at_ms"))
    articles = news_feed.get("articles")
    max_age = _int(policy.get("max_snapshot_age_ms"))
    if snapshot_at is None or available_at is None or not isinstance(articles, (list, tuple)) or max_age is None:
        return {**_base(63, "invalid_request", cutoff), "reason": "snapshot_timestamps_articles_and_age_policy_required"}
    future_snapshot = snapshot_at > cutoff or available_at > cutoff
    stale_snapshot = cutoff - snapshot_at > max_age if snapshot_at <= cutoff else True
    eligible, rejected = [], []
    for article in articles:
        if not isinstance(article, dict):
            rejected.append("malformed_article"); continue
        aid = _text(article.get("article_id"))
        published = _int(article.get("published_at_ms"))
        observed = _int(article.get("observed_at_ms"))
        available = _int(article.get("available_at_ms"))
        evidence = _text(article.get("evidence_id"))
        if not aid or published is None or observed is None or available is None or not evidence:
            rejected.append("missing_article_point_in_time_fields"); continue
        if published > cutoff or observed > cutoff or available > cutoff or available < observed:
            rejected.append("article_not_available_at_decision_time"); continue
        eligible.append({"article_id": aid, "published_at_ms": published,
                         "observed_at_ms": observed, "available_at_ms": available,
                         "evidence_id": evidence})
    canonical = sorted(eligible, key=lambda x: x["article_id"])
    digest = _digest({"snapshot_at_ms": snapshot_at, "available_at_ms": available_at,
                      "decision_time_ms": cutoff, "articles": canonical})
    coverage_declared = news_feed.get("coverage_complete") is True
    ok = not future_snapshot and not stale_snapshot and (bool(canonical) or coverage_declared) and not rejected
    feed_sources = news_feed.get("feeds", {})
    feed_source_ids = set()
    if isinstance(feed_sources, dict):
        for descriptor in feed_sources.values():
            if isinstance(descriptor, dict) and _text(descriptor.get("source_id")):
                feed_source_ids.add(_text(descriptor.get("source_id")))
    feed_source_ids.update({_text(x.get("source_id")) for x in articles
                            if isinstance(x, dict) and _text(x.get("source_id"))})
    return {**_base(63, "available" if ok else "partial", cutoff),
            "source_id": "storm_genesis_news_point_in_time_snapshot",
            "source_ids": sorted(feed_source_ids),
            "evidence_ids": ["news-snapshot:" + digest],
            "snapshot_at_ms": snapshot_at, "available_at_ms": cutoff,
            "source_available_at_ms": available_at,
            "decision_time_ms": cutoff, "snapshot_age_ms": max(0, cutoff-snapshot_at),
            "snapshot_digest_sha256": digest, "eligible_articles": canonical,
            "rejected": rejected, "future_snapshot": future_snapshot,
            "stale_snapshot": stale_snapshot, "coverage_declared_complete": coverage_declared,
            "no_lookahead_verified": ok}


def bridge_news_to_genesis(
    news_alert: Any, *, observed_at_ms: int, lesson_results_1_to_63: Any = None,
    feed_policy: dict | None = None, snapshot_policy: dict | None = None,
) -> dict:
    """64: final read-only bridge from the existing V23 News panel to Genesis.

    RSS sentiment is deliberately not inferred. The existing app block_trading
    flag is carried as a separate operational fact and never converted to a vote.
    """
    now = _int(observed_at_ms)
    if now is None or not isinstance(news_alert, dict):
        return {**_base(64, "invalid_request", now), "reason": "news_alert_and_observation_time_required",
                "news_packet_ready": False, "full_curriculum_ready": False, "bridge_ready": False}
    feed = news_alert.get("genesis_news_feed")
    if not isinstance(feed, dict):
        return {**_base(64, "partial", now), "reason": "GENESIS_NEWS_FEED_METADATA_MISSING",
                "news_packet_ready": False, "full_curriculum_ready": False, "bridge_ready": False}
    feed_meta = feed.get("feeds")
    articles = feed.get("articles")
    health = audit_news_feed_health(feed_meta, observed_at_ms=now,
                                    policy=feed_policy or {"max_age_ms": 900_000,
                                                           "required_feed_ids": list(_REQUIRED_FEEDS)})
    lifecycle = audit_article_lifecycle(articles, observed_at_ms=now)
    snapshot = build_point_in_time_news_snapshot(
        feed, decision_time_ms=now,
        policy=snapshot_policy or {"max_snapshot_age_ms": 900_000})
    # The article lifecycle audit is mandatory: missing correction/retraction
    # lineage means the packet may still be displayed, but is not certified ready.
    news_ready = (health.get("status") == "available"
                  and snapshot.get("no_lookahead_verified") is True
                  and lifecycle.get("status") == "available"
                  and lifecycle.get("lifecycle_coverage_complete") is True)
    upstream = lesson_results_1_to_63 if isinstance(lesson_results_1_to_63, dict) else {}
    l60_raw = upstream.get("60", upstream.get(60, {}))
    l60 = l60_raw.get("result", l60_raw) if isinstance(l60_raw, dict) else {}
    l60_ready = isinstance(l60, dict) and l60.get("audit_ready") is True
    missing_upstream = [n for n in range(1, 64) if str(n) not in upstream and n not in upstream]
    invalid_upstream = []
    for lesson in range(1, 64):
        raw = upstream.get(str(lesson), upstream.get(lesson))
        if not isinstance(raw, dict):
            continue
        result = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        status = result.get("status", raw.get("status"))
        observed_raw = raw.get("observed_at_ms")
        inner_observed_raw = result.get("observed_at_ms")
        available_raw = raw.get("available_at_ms")
        inner_available_raw = result.get("available_at_ms")
        observed = _int(observed_raw if observed_raw is not None else inner_observed_raw)
        available = _int(available_raw if available_raw is not None else inner_available_raw)
        identity_invalid = False
        if raw is not result:
            if (raw.get("status") is not None and result.get("status") is not None
                    and raw.get("status") != result.get("status")):
                identity_invalid = True
            if (observed_raw is not None and inner_observed_raw is not None
                    and observed_raw != inner_observed_raw):
                identity_invalid = True
            if (available_raw is not None and inner_available_raw is not None
                    and available_raw != inner_available_raw):
                identity_invalid = True
        source_ids, evidence_ids = set(), set()
        for item in (raw, result) if raw is not result else (raw,):
            source_raw = item.get("source_id")
            source = _text(source_raw)
            if source_raw is not None and source is None:
                identity_invalid = True
            if source:
                source_ids.add(source)
            for key, target in (("source_ids", source_ids), ("evidence_ids", evidence_ids)):
                values = item.get(key, [])
                if key in item and not isinstance(values, (list, tuple)):
                    identity_invalid = True
                    continue
                cleaned = [_text(value) for value in values]
                valid = [value for value in cleaned if value is not None]
                if any(value is None for value in cleaned) or len(valid) != len(set(valid)):
                    identity_invalid = True
                target.update(valid)
        if (status not in {"available", "ok"} or observed is None or available is None
                or observed > now or available > now or available < observed
                or not source_ids or not evidence_ids or identity_invalid):
            invalid_upstream.append(lesson)
    full_ready = l60_ready and not missing_upstream and not invalid_upstream
    packet_articles = snapshot.get("eligible_articles", [])
    lifecycle_rows = lifecycle.get("articles", [])
    lifecycle_by_id = {
        row.get("article_id"): row for row in lifecycle_rows
        if isinstance(row, dict) and row.get("article_id")
    }
    excluded_lifecycle_ids = {
        row.get("article_id") for row in lifecycle_rows
        if isinstance(row, dict) and row.get("lifecycle_status") == "retracted"
    }
    for row in lifecycle_rows:
        if not isinstance(row, dict):
            continue
        if row.get("supersedes_article_id"):
            excluded_lifecycle_ids.add(row["supersedes_article_id"])
        if row.get("retracts_article_id"):
            excluded_lifecycle_ids.add(row["retracts_article_id"])
    packet_articles = [
        row for row in packet_articles
        if row.get("article_id") not in excluded_lifecycle_ids
    ]
    active_lifecycle_rows = [
        lifecycle_by_id[row.get("article_id")] for row in packet_articles
        if row.get("article_id") in lifecycle_by_id
    ]
    macro_events, invalid_macro_events = [], []
    for event in feed.get("macro_events", []):
        if not isinstance(event, dict):
            invalid_macro_events.append("malformed_event")
            continue
        event_id, source_id = _text(event.get("event_id")), _text(event.get("source_id"))
        event_time = _int(event.get("event_time_ms"))
        published = _int(event.get("published_at_ms"))
        first_seen = _int(event.get("first_seen_at_ms"))
        observed = _int(event.get("observed_at_ms"))
        available = _int(event.get("available_at_ms"))
        # Calendar records expose a scheduled event time, not necessarily the
        # original publisher announcement time. Keep first-seen separate.
        if (not event_id or source_id != "forex_factory_calendar" or event_time is None
                or first_seen is None or observed is None or available is None
                or (published is not None and published > now)
                or first_seen > now or observed > now or available > now
                or available < observed or first_seen < observed):
            invalid_macro_events.append(event_id or "missing_event_id")
            continue
        macro_events.append({"event_id": event_id, "source_id": source_id,
                             "event_time_ms": event_time, "published_at_ms": published,
                             "first_seen_at_ms": first_seen,
                             "announcement_time_known": event.get("announcement_time_known") is True,
                             "observed_at_ms": observed, "available_at_ms": available,
                             "currency": _text(event.get("currency")),
                             "impact": _text(event.get("impact")),
                             "title": _text(event.get("title"))})
    macro_coverage_ok = not invalid_macro_events
    news_packet_ready = (news_ready and (bool(packet_articles)
                           or feed.get("coverage_complete") is True) and macro_coverage_ok)
    packet = {"schema_version": "storm-genesis-news-evidence-v1",
              "symbol": _text(feed.get("symbol")) or _text(news_alert.get("asset")),
              "snapshot_digest_sha256": snapshot.get("snapshot_digest_sha256"),
              "snapshot_at_ms": feed.get("snapshot_at_ms"),
              "decision_time_ms": now,
              "articles": packet_articles,
              "article_lifecycle": active_lifecycle_rows,
              "lifecycle_excluded_article_ids": sorted(x for x in excluded_lifecycle_ids if x),
              "lifecycle_coverage_complete": lifecycle.get("lifecycle_coverage_complete") is True,
              "macro_events": macro_events,
              "macro_event_rejections": invalid_macro_events,
              "fear_greed": news_alert.get("fear_greed"),
              "feed_health": health.get("feed_checks", {}),
              "source_integrity": "metadata_checked_not_cryptographically_authenticated",
              "rss_sentiment": "NOT_INFERRED",
              "fear_greed_is_separate_context": True,
              "existing_news_block_trading": news_alert.get("block_trading") is True,
              "existing_news_block_reason": _text(news_alert.get("alert_text")),
              "trade_authorization": False}
    packet_id = "genesis-news-packet:" + _digest(packet)
    status = "available" if news_packet_ready else "partial"
    return {**_base(64, status, now),
            "source_id": "storm_genesis_v23_news_bridge",
            "source_ids": sorted({x for x in health.get("source_ids", []) if x}),
            "evidence_ids": ([packet_id] if news_packet_ready else []),
            "event_ids": sorted({str(x.get("event_id")) for x in macro_events}),
            "news_packet": packet, "news_packet_id": packet_id,
            "news_packet_ready": news_packet_ready,
            "full_curriculum_ready": full_ready,
            "bridge_ready": news_packet_ready and full_ready,
            "lesson_60_audit_ready": l60_ready,
            "missing_upstream_lessons": missing_upstream,
            "invalid_upstream_lessons": sorted(set(invalid_upstream)),
            "lesson_61_feed_health": health,
            "lesson_62_lifecycle": lifecycle,
            "lifecycle_excluded_article_ids": sorted(x for x in excluded_lifecycle_ids if x),
            "lesson_63_point_in_time_snapshot": snapshot,
            "rss_sentiment_inferred": False,
            "fear_greed_used_as_news_sentiment": False,
            "existing_news_gate_modified": False,
            "genesis_score": None, "verdict": "UNKNOWN",
            "reason_codes": (["LESSON_60_AUDIT_NOT_READY"] if not l60_ready else [])
                           + (["UPSTREAM_LESSONS_1_TO_63_MISSING"] if missing_upstream else [])
                           + (["UPSTREAM_LESSONS_1_TO_63_INVALID"] if invalid_upstream else [])
                           + (["NEWS_FEED_OR_SNAPSHOT_NOT_READY"] if not news_packet_ready else []),
            "operational_news_block_trading": news_alert.get("block_trading") is True}


def build_news_panel_context(news_alert: dict, *, observed_at_ms: int) -> dict:
    """Panel-only view; may package news, but cannot claim the full L1-L64 chain is ready."""
    result = bridge_news_to_genesis(news_alert, observed_at_ms=observed_at_ms)
    return {"scope": "NEWS_PANEL_ONLY", "status": result.get("status", "partial"),
            "news_packet_ready": result.get("news_packet_ready", False),
            "full_curriculum_ready": False, "bridge_ready": False,
            "rss_sentiment_inferred": False, "genesis_score": None, "verdict": "UNKNOWN",
            "reason_codes": result.get("reason_codes", []),
            "feed_health": result.get("lesson_61_feed_health", {}),
            "snapshot": result.get("lesson_63_point_in_time_snapshot", {}),
            "article_count": len((result.get("news_packet") or {}).get("articles", [])),
            "packet_id": result.get("news_packet_id")}


def run_lessons_61_to_64(payload: dict, *, observed_at_ms: int) -> dict:
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_request", "mode": "SHADOW_ONLY",
                "lessons": {}, "genesis_score": None, "verdict": "UNKNOWN", "real_orders_enabled": False}
    news_alert = payload.get("news_alert")
    if not isinstance(news_alert, dict):
        news_alert = {}
    upstream = dict(payload.get("lesson_results_1_to_60")) if isinstance(payload.get("lesson_results_1_to_60"), dict) else {}
    first_pass = bridge_news_to_genesis(news_alert, observed_at_ms=now,
                                        lesson_results_1_to_63=upstream,
                                        feed_policy=payload.get("feed_policy"),
                                        snapshot_policy=payload.get("snapshot_policy"))
    lessons = {"61": first_pass.get("lesson_61_feed_health", {}),
               "62": first_pass.get("lesson_62_lifecycle", {}),
               "63": first_pass.get("lesson_63_point_in_time_snapshot", {})}
    for num, item in lessons.items():
        upstream[num] = {"result": item, "status": item.get("status"),
                         "source_id": item.get("source_id"), "source_ids": item.get("source_ids", []),
                         "observed_at_ms": item.get("observed_at_ms"),
                         "available_at_ms": item.get("available_at_ms"),
                         "evidence_ids": item.get("evidence_ids", []),
                         "event_ids": item.get("event_ids", [])}
    result64 = bridge_news_to_genesis(news_alert, observed_at_ms=now,
                                      lesson_results_1_to_63=upstream,
                                      feed_policy=payload.get("feed_policy"),
                                      snapshot_policy=payload.get("snapshot_policy"))
    lessons["64"] = result64
    return {"version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY",
            "read_only": True, "lessons": lessons,
            "news_packet_ready": result64.get("news_packet_ready", False),
            "bridge_ready": result64.get("bridge_ready", False),
            "full_curriculum_ready": result64.get("full_curriculum_ready", False),
            "news_packet": result64.get("news_packet"),
            "genesis_score": None, "verdict": "UNKNOWN", "real_orders_enabled": False,
            "affects_radar_membership": False, "affects_radar_order": False,
            "affects_radar_rank": False}
