"""Storm Genesis lessons 56-60: news evidence quality and stage audit.

Read-only, point-in-time and fail-closed. This module never creates a trade signal.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

VERSION = "storm-genesis-lessons-56-60-v1"
_ALLOWED_HOSTS = {"coindesk.com", "www.coindesk.com", "cointelegraph.com", "www.cointelegraph.com"}
_TRACKING_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid"}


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


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _base(lesson: int, status: str, now: int | None) -> dict:
    return {
        "version": VERSION, "lesson": lesson, "status": status,
        "observed_at_ms": now, "available_at_ms": now,
        "source_id": None, "source_ids": [], "evidence_ids": [], "event_ids": [],
        "score": None, "stance": "unknown", "directional_vote": False,
        "independent_vote": False, "mode": "SHADOW_ONLY", "read_only": True,
        "real_orders_enabled": False, "affects_radar_membership": False,
        "affects_radar_order": False, "affects_radar_rank": False,
    }


def parse_published_at_ms(value: Any) -> int | None:
    """Parse RSS RFC-2822 or ISO timestamps without guessing a missing timezone."""
    raw = _text(value)
    if raw is None:
        return None
    parsed = None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (TypeError, ValueError, OverflowError):
            return None
    if parsed.tzinfo is None:
        return None
    return int(parsed.astimezone(timezone.utc).timestamp() * 1000)


def canonical_news_url(value: Any) -> str | None:
    raw = _text(value)
    if raw is None:
        return None
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        if parts.scheme.lower() != "https" or host not in _ALLOWED_HOSTS or parts.username or parts.password:
            return None
        query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                 if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_KEYS]
        path = re.sub(r"/+", "/", parts.path or "/").rstrip("/") or "/"
        return urlunsplit(("https", host, path, urlencode(query, doseq=True), ""))
    except (TypeError, ValueError):
        return None


def _stable_id(prefix: str, value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return prefix + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def audit_news_articles(
    articles: Any, *, observed_at_ms: int, feed_metadata: dict, policy: dict,
) -> dict:
    """56: validate RSS article provenance and point-in-time availability."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(articles, (list, tuple)) or not isinstance(feed_metadata, dict) or not isinstance(policy, dict):
        return {**_base(56, "invalid_request", now), "reason": "articles_feed_metadata_policy_and_time_required"}
    max_age = _int(policy.get("max_age_ms"))
    future_skew = _int(policy.get("max_future_skew_ms"))
    if max_age is None or future_skew is None:
        return {**_base(56, "invalid_request", now), "reason": "explicit_news_age_policy_required"}

    accepted, rejected = [], {"malformed": 0, "unknown_source": 0, "bad_url": 0,
                             "bad_published_at": 0, "future_or_stale": 0, "missing_feed_metadata": 0}
    source_ids, evidence_ids = set(), set()
    allowed_sources = {"CoinDesk": ("coindesk_rss", "coindesk"),
                       "CoinTelegraph": ("cointelegraph_rss", "cointelegraph")}
    for raw in articles:
        if not isinstance(raw, dict):
            rejected["malformed"] += 1
            continue
        title, source, url = _text(raw.get("title")), _text(raw.get("source")), canonical_news_url(raw.get("url"))
        published_raw = raw.get("published_at_ms")
        published = (_int(published_raw) if published_raw is not None
                     else parse_published_at_ms(raw.get("published_at")))
        if not title or not source:
            rejected["malformed"] += 1
            continue
        if source not in allowed_sources:
            rejected["unknown_source"] += 1
            continue
        if url is None:
            rejected["bad_url"] += 1
            continue
        if published is None:
            rejected["bad_published_at"] += 1
            continue
        source_id, group = allowed_sources[source]
        supplied_source_id = _text(raw.get("source_id"))
        if supplied_source_id is not None and supplied_source_id != source_id:
            rejected["unknown_source"] += 1
            continue
        meta = feed_metadata.get(source_id)
        if not isinstance(meta, dict):
            rejected["missing_feed_metadata"] += 1
            continue
        fetched = _int(meta.get("observed_at_ms"))
        available = _int(meta.get("available_at_ms"))
        feed_status = _text(meta.get("status"))
        if (fetched is None or available is None or available < fetched or available > now
                or fetched > now or feed_status not in {"fresh", "cache_hit"}
                or now - fetched > max_age):
            rejected["missing_feed_metadata"] += 1
            continue
        if published > fetched + future_skew or published > now:
            rejected["future_or_stale"] += 1
            continue
        article_observed = (_int(raw.get("observed_at_ms"))
                            if "observed_at_ms" in raw else fetched)
        article_available = (_int(raw.get("available_at_ms"))
                             if "available_at_ms" in raw else available)
        if (article_observed is None or article_available is None
                or article_observed != fetched or article_available != available
                or published > fetched + future_skew or published > now
                or article_observed > now or article_available > now
                or article_available < article_observed
                or now - article_observed > max_age):
            rejected["future_or_stale"] += 1
            continue
        article_key = _stable_id("article:", {"source": source_id, "url": url,
                                               "published_at_ms": published, "title": title.casefold()})
        item = {"article_id": article_key, "event_id": article_key,
                "source": source, "source_id": source_id, "source_group": group,
                "url": url, "title": title, "published_at_ms": published,
                "observed_at_ms": article_observed, "available_at_ms": article_available,
                "evidence_id": article_key, "language": _text(raw.get("language")),
                "raw_title_hash": hashlib.sha256(title.encode("utf-8")).hexdigest()}
        accepted.append(item)
        source_ids.add(source_id)
        evidence_ids.add(article_key)
    status = "available" if accepted and not any(rejected.values()) else "partial"
    return {**_base(56, status, now), "available_at_ms": now,
            "source_id": "storm_genesis_news_article_audit",
            "source_ids": sorted(source_ids), "evidence_ids": sorted(evidence_ids),
            "event_ids": sorted(x["event_id"] for x in accepted),
            "articles": accepted, "accepted_count": len(accepted), "rejected": rejected,
            "canonicalization": "https_allowlisted_host_remove_tracking_query_and_fragment",
            "provider_authenticity_cryptographically_proven": False,
            "content_truth_verified": False}


def map_news_assets(
    articles: Any, *, target_asset: str, alias_registry: dict, observed_at_ms: int,
) -> dict:
    """57: map headlines only through an explicit caller-supplied alias registry."""
    now = _int(observed_at_ms)
    target = _text(target_asset)
    if now is None or not target or not isinstance(articles, (list, tuple)) or not isinstance(alias_registry, dict):
        return {**_base(57, "invalid_request", now), "reason": "target_asset_articles_and_explicit_alias_registry_required"}
    aliases = alias_registry.get(target)
    if not isinstance(aliases, (list, tuple)) or not aliases:
        return {**_base(57, "invalid_request", now), "reason": "target_asset_aliases_missing"}
    normalized = sorted({str(x).strip() for x in aliases if isinstance(x, str) and x.strip()}, key=len, reverse=True)
    if not normalized:
        return {**_base(57, "invalid_request", now), "reason": "target_asset_aliases_empty"}
    out, ids, sources = [], set(), set()
    for row in articles:
        if not isinstance(row, dict):
            continue
        title = _text(row.get("title")) or ""
        matches = [alias for alias in normalized
                   if re.search(r"(?<![A-Za-z0-9])" + re.escape(alias) + r"(?![A-Za-z0-9])", title, re.IGNORECASE)]
        matched = bool(matches)
        out.append({"article_id": row.get("article_id"), "asset_id": target if matched else None,
                    "scope": "asset_specific" if matched else "unresolved_or_market_wide",
                    "matched_aliases": sorted(set(matches), key=len, reverse=True),
                    "evidence_id": row.get("evidence_id"), "source_id": row.get("source_id")})
        if row.get("evidence_id"):
            ids.add(row["evidence_id"])
        if row.get("source_id"):
            sources.add(row["source_id"])
    return {**_base(57, "available" if out else "partial", now),
            "source_id": "storm_genesis_news_asset_mapper",
            "source_ids": sorted(sources), "evidence_ids": sorted(ids),
            "mappings": out, "target_asset": target,
            "mapping_method": "explicit_alias_registry_only",
            "unknown_is_not_treated_as_asset_mention": True}


def _normalize_title(value: str) -> str:
    value = value.casefold()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"[^\w\s]", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def cluster_syndicated_articles(
    articles: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """58: cluster syndicated/repeated headlines; provider count is not event count."""
    now = _int(observed_at_ms)
    threshold = _num(policy.get("title_similarity_threshold")) if isinstance(policy, dict) else None
    window = _int(policy.get("max_publication_skew_ms")) if isinstance(policy, dict) else None
    if now is None or not isinstance(articles, (list, tuple)) or threshold is None or not 0.5 <= threshold <= 1 or window is None:
        return {**_base(58, "invalid_request", now), "reason": "articles_and_explicit_clustering_policy_required"}
    clusters: list[dict] = []
    for article in articles:
        if not isinstance(article, dict) or not _text(article.get("article_id")):
            continue
        title = _normalize_title(_text(article.get("title")) or "")
        url = _text(article.get("url"))
        published = _int(article.get("published_at_ms"))
        if not title or published is None:
            continue
        found = None
        for cluster in clusters:
            same_url = bool(url and url == cluster["canonical_url"])
            skew_ok = abs(published - cluster["published_at_ms"]) <= window
            similarity = SequenceMatcher(None, title, cluster["normalized_title"]).ratio()
            if same_url or (skew_ok and similarity >= threshold):
                found = cluster
                break
        if found is None:
            clusters.append({"cluster_id": _stable_id("story:", title),
                             "normalized_title": title, "canonical_url": url,
                             "published_at_ms": published, "articles": []})
            found = clusters[-1]
        found["articles"].append(article)
    items = []
    for cluster in clusters:
        rows = cluster.pop("articles")
        items.append({"cluster_id": cluster["cluster_id"],
                      "article_ids": sorted({x["article_id"] for x in rows}),
                      "source_ids": sorted({x.get("source_id") for x in rows if x.get("source_id")}),
                      "source_groups": sorted({x.get("source_group") for x in rows if x.get("source_group")}),
                      "published_at_ms": min(x["published_at_ms"] for x in rows),
                      "duplicate_article_count": max(0, len(rows)-1),
                      "syndicated_across_sources": len({x.get("source_id") for x in rows}) > 1,
                      "independent_event_count": 1,
                      "evidence_ids": sorted({x.get("evidence_id") for x in rows if x.get("evidence_id")})})
    return {**_base(58, "available" if items else "partial", now),
            "source_id": "storm_genesis_news_syndication_clusterer",
            "source_ids": sorted({s for x in items for s in x["source_ids"]}),
            "evidence_ids": sorted({e for x in items for e in x["evidence_ids"]}),
            "clusters": items, "raw_article_count": len(articles),
            "unique_story_count": len(items),
            "syndicated_cluster_count": sum(x["syndicated_across_sources"] for x in items),
            "provider_count_is_not_event_count": True,
            "claim_truth_verified": False}


def measure_closed_bar_news_reaction(
    articles: Any, bars: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """59: descriptive closed-bar reaction window; never claims article causality."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(articles, (list, tuple)) or not isinstance(bars, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(59, "invalid_request", now), "reason": "articles_closed_bars_policy_and_time_required"}
    interval = _int(policy.get("interval_ms")); window = _int(policy.get("reaction_window_ms"))
    tolerance = _int(policy.get("max_boundary_distance_ms"))
    instrument = _text(policy.get("instrument_id"))
    if None in (interval, window, tolerance, instrument):
        return {**_base(59, "invalid_request", now), "reason": "instrument_and_explicit_reaction_window_policy_required"}
    parsed = []
    seen = set()
    for raw in bars:
        if not isinstance(raw, dict) or raw.get("is_closed") is not True:
            continue
        stamp, available, close = (_int(raw.get("close_time_ms")), _int(raw.get("available_at_ms")), _num(raw.get("close")))
        source, evidence = _text(raw.get("source_id")), _text(raw.get("evidence_id"))
        bar_instrument = _text(raw.get("instrument_id"))
        if None in (stamp, available, close, source, evidence, bar_instrument):
            return {**_base(59, "invalid_data", now), "reason": "closed_bar_identity_missing"}
        if bar_instrument != instrument:
            return {**_base(59, "invalid_data", now), "reason": "closed_bar_instrument_mismatch"}
        if close <= 0 or available < stamp or available > now or stamp > now:
            continue
        if stamp in seen:
            return {**_base(59, "invalid_data", now), "reason": "duplicate_closed_bar_timestamp"}
        seen.add(stamp)
        parsed.append({"time": stamp, "available": available, "close": close,
                       "source": source, "evidence": evidence})
    parsed.sort(key=lambda x: x["time"])
    results, ids, sources = [], set(), set()
    for article in articles:
        if not isinstance(article, dict):
            continue
        pub, aid = _int(article.get("published_at_ms")), _text(article.get("article_id"))
        if pub is None or aid is None:
            continue
        before = [x for x in parsed if x["time"] <= pub]
        after = [x for x in parsed if x["time"] >= pub + window]
        if not before or not after:
            continue
        left, right = before[-1], after[0]
        if (pub-left["time"] > tolerance or right["time"]-(pub+window) > tolerance
                or right["time"] <= left["time"]):
            continue
        if left["source"] != right["source"]:
            continue
        between = [x for x in parsed if left["time"] <= x["time"] <= right["time"]]
        if any(b["time"] - a["time"] != interval for a, b in zip(between, between[1:])):
            continue
        if right["time"] - left["time"] < window:
            continue
        pct = (right["close"] / left["close"] - 1.0) * 100.0
        if not math.isfinite(pct):
            continue
        results.append({"article_id": aid, "source_id": left["source"],
                        "pre_close_time_ms": left["time"], "post_close_time_ms": right["time"],
                        "reaction_window_return_pct": pct, "evidence_ids": [left["evidence"], right["evidence"]],
                        "causal_impact_established": False})
        ids.update((left["evidence"], right["evidence"], aid)); sources.add(left["source"])
    return {**_base(59, "available" if results else "partial", now),
            "instrument_id": instrument,
            "source_id": "storm_genesis_closed_bar_news_reaction",
            "source_ids": sorted(sources), "evidence_ids": sorted(ids),
            "article_reactions": results, "measured_article_count": len(results),
            "causal_impact_established": False,
            "warning": "DESCRIPTIVE_ASSOCIATION_ONLY_NOT_A_CAUSAL_OR_PROFIT_ESTIMATE"}


def coordinate_lessons_1_to_59(lesson_results: Any, *, observed_at_ms: int) -> dict:
    """60: non-voting stage audit and roll-up of existing domain ballots; requires L55."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(lesson_results, dict):
        return {**_base(60, "invalid_request", now), "reason": "lesson_results_and_time_required"}
    missing, partial, invalid, no_source, no_evidence = [], [], [], [], []
    invalid_identity_lessons: list[int] = []
    invalid_candidate_side_lessons: list[int] = []
    invalid_candidate_instrument_lessons: list[int] = []
    candidate_sides: dict[int, str] = {}
    candidate_instruments: dict[int, str] = {}
    evidence_owners: dict[str, list[int]] = {}
    event_owners: dict[str, list[int]] = {}
    for lesson in range(1, 60):
        raw = lesson_results.get(str(lesson), lesson_results.get(lesson))
        if not isinstance(raw, dict):
            missing.append(lesson); continue
        result = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        outer_status, inner_status = raw.get("status"), result.get("status")
        status = inner_status if inner_status is not None else outer_status
        if status not in {"available", "ok"}:
            partial.append(lesson)
        if outer_status is not None and inner_status is not None and outer_status != inner_status:
            invalid.append(lesson)
        wrapper_observed = raw.get("observed_at_ms")
        result_observed = result.get("observed_at_ms")
        wrapper_available = raw.get("available_at_ms")
        result_available = result.get("available_at_ms")
        timestamp_conflict = (
            wrapper_observed is not None and result_observed is not None
            and wrapper_observed != result_observed
        ) or (
            wrapper_available is not None and result_available is not None
            and wrapper_available != result_available
        )
        observed = wrapper_observed if wrapper_observed is not None else result_observed
        available = wrapper_available if wrapper_available is not None else result_available
        obs, av = _int(observed), _int(available)
        if (timestamp_conflict or obs is None or av is None
                or obs > now or av > now or av < obs):
            invalid.append(lesson)
        sources, evidence, events = set(), set(), set()
        identity_invalid = False
        for item in (raw, result) if raw is not result else (raw,):
            sid_raw = item.get("source_id")
            sid = _text(sid_raw)
            if sid_raw is not None and sid is None:
                identity_invalid = True
            if sid: sources.add(sid)
            for key, target in (("source_ids", sources),
                                ("evidence_ids", evidence), ("event_ids", events)):
                vals = item.get(key, [])
                if key in item and not isinstance(vals, (list, tuple)):
                    identity_invalid = True
                    continue
                cleaned = [_text(value) for value in vals]
                valid = [value for value in cleaned if value is not None]
                if any(value is None for value in cleaned) or len(valid) != len(set(valid)):
                    identity_invalid = True
                target.update(valid)
        if identity_invalid:
            invalid_identity_lessons.append(lesson)
            invalid.append(lesson)
        if not sources: no_source.append(lesson)
        if not evidence: no_evidence.append(lesson)
        # Side-aware lessons must describe the same candidate hypothesis.
        if lesson in {31, 36, 41, 43, 44}:
            outer_side = _text(raw.get("candidate_side"))
            inner_side = _text(result.get("candidate_side"))
            if outer_side is not None and inner_side is not None and outer_side != inner_side:
                invalid_candidate_side_lessons.append(lesson)
            side = inner_side if inner_side is not None else outer_side
            if side not in {"long", "short"}:
                invalid_candidate_side_lessons.append(lesson)
            else:
                candidate_sides[lesson] = side
            outer_instrument = _text(raw.get("instrument_id"))
            inner_instrument = _text(result.get("instrument_id"))
            if (outer_instrument is not None and inner_instrument is not None
                    and outer_instrument != inner_instrument):
                invalid_candidate_instrument_lessons.append(lesson)
            instrument_id = inner_instrument if inner_instrument is not None else outer_instrument
            if instrument_id is None:
                invalid_candidate_instrument_lessons.append(lesson)
            else:
                candidate_instruments[lesson] = instrument_id
        # Lessons 57-59 are declared derived transforms, not new market observations.
        if lesson not in {57, 58, 59, 60}:
            for value in evidence: evidence_owners.setdefault(value, []).append(lesson)
            for value in events: event_owners.setdefault(value, []).append(lesson)
    overlaps = {key: sorted(set(val)) for key, val in evidence_owners.items() if len(set(val)) > 1}
    event_overlaps = {key: sorted(set(val)) for key, val in event_owners.items() if len(set(val)) > 1}
    raw55 = lesson_results.get("55", lesson_results.get(55, {}))
    r55 = raw55.get("result", raw55) if isinstance(raw55, dict) else {}
    l55_ready = isinstance(r55, dict) and r55.get("audit_ready") is True
    candidate_side_mismatch = len(set(candidate_sides.values())) > 1
    candidate_instrument_mismatch = len(set(candidate_instruments.values())) > 1
    side_contract_ready = (not invalid_candidate_side_lessons and not candidate_side_mismatch
                           and not invalid_candidate_instrument_lessons and not candidate_instrument_mismatch
                           and set(candidate_sides) == {31, 36, 41, 43, 44}
                           and set(candidate_instruments) == {31, 36, 41, 43, 44})
    ready = (not (missing or partial or invalid or no_source or no_evidence or overlaps or event_overlaps
                  or invalid_candidate_side_lessons or candidate_side_mismatch
                  or invalid_candidate_instrument_lessons or candidate_instrument_mismatch)
             and side_contract_ready and l55_ready)

    # Roll up the L40 domain ballots and add the directional observations from
    # lessons 41, 43 and 44. The coordinator itself casts no independent vote.
    raw40 = lesson_results.get("40", lesson_results.get(40, {}))
    r40 = raw40.get("result", raw40) if isinstance(raw40, dict) else {}
    l40_ready = isinstance(r40, dict) and r40.get("vote_ready") is True
    domain_votes = {}
    base_domains = r40.get("domain_votes", {}) if isinstance(r40, dict) else {}
    if isinstance(base_domains, dict):
        for name, vote_row in base_domains.items():
            if isinstance(vote_row, dict):
                domain_votes[str(name)] = {
                    "vote": vote_row.get("vote", "abstain"),
                    "supports": list(vote_row.get("supports", [])),
                    "contradicts": list(vote_row.get("contradicts", [])),
                    "neutral": list(vote_row.get("neutral", [])),
                    "unknown": list(vote_row.get("unknown", [])),
                }
    for lesson_id, domain in ((41, "liquidation_pressure"),
                              (43, "order_book_pressure"),
                              (44, "aggressor_flow")):
        raw = lesson_results.get(str(lesson_id), lesson_results.get(lesson_id, {}))
        result = raw.get("result") if isinstance(raw, dict) and isinstance(raw.get("result"), dict) else raw
        row = {"vote": "abstain", "supports": [], "contradicts": [], "neutral": [], "unknown": []}
        if isinstance(result, dict):
            stance = raw.get("stance", result.get("stance", "unknown")) if isinstance(raw, dict) else "unknown"
            status = result.get("status", raw.get("status") if isinstance(raw, dict) else None)
            if status in {"available", "ok"} and stance in {"supports", "contradicts", "neutral"}:
                row[stance].append(lesson_id)
                row["vote"] = "supports" if stance == "supports" else (
                    "contradicts" if stance == "contradicts" else "abstain")
            else:
                row["unknown"].append(lesson_id)
        else:
            row["unknown"].append(lesson_id)
        domain_votes[domain] = row

    supporting_domains = [name for name, row in domain_votes.items() if row.get("vote") == "supports"]
    contradicting_domains = [name for name, row in domain_votes.items() if row.get("vote") == "contradicts"]
    mixed_domains = [name for name, row in domain_votes.items() if row.get("vote") == "mixed"]
    non_neutral_domain_count = len(supporting_domains) + len(contradicting_domains)
    if mixed_domains or (supporting_domains and contradicting_domains):
        rolled_vote = "MIXED"
    elif len(supporting_domains) >= 3 and len(supporting_domains) > len(contradicting_domains):
        rolled_vote = "SUPPORTS_EVIDENCE"
    elif len(contradicting_domains) >= 3 and len(contradicting_domains) > len(supporting_domains):
        rolled_vote = "CONTRADICTS_EVIDENCE"
    else:
        rolled_vote = "ABSTAIN"
    vote_ready = (ready and l40_ready and non_neutral_domain_count >= 3
                  and not mixed_domains and not (supporting_domains and contradicting_domains))
    if not vote_ready:
        rolled_vote = "ABSTAIN"
    ballot_lesson_ids = sorted({
        int(lesson_id)
        for row in domain_votes.values()
        for field in ("supports", "contradicts")
        for lesson_id in row.get(field, [])
        if isinstance(lesson_id, int) and not isinstance(lesson_id, bool)
    })
    neutral_or_unknown_lesson_ids = sorted({
        int(lesson_id)
        for row in domain_votes.values()
        for field in ("neutral", "unknown")
        for lesson_id in row.get(field, [])
        if isinstance(lesson_id, int) and not isinstance(lesson_id, bool)
    })
    reasons = []
    if missing: reasons.append("LESSON_1_TO_59_MISSING")
    if partial: reasons.append("LESSON_1_TO_59_NOT_AVAILABLE")
    if invalid: reasons.append("LESSON_TIME_OR_WRAPPER_CONFLICT")
    if invalid_identity_lessons: reasons.append("LESSON_PROVENANCE_IDENTITY_MALFORMED_OR_DUPLICATED")
    if no_source: reasons.append("LESSON_SOURCE_IDENTITY_MISSING")
    if no_evidence: reasons.append("LESSON_EVIDENCE_IDENTITY_MISSING")
    if overlaps or event_overlaps: reasons.append("CROSS_LESSON_DOUBLE_COUNTING")
    if invalid_candidate_side_lessons: reasons.append("CANDIDATE_SIDE_IDENTITY_MISSING_OR_CONFLICTED")
    if candidate_side_mismatch: reasons.append("CANDIDATE_SIDE_MISMATCH_ACROSS_LESSONS")
    if invalid_candidate_instrument_lessons: reasons.append("CANDIDATE_INSTRUMENT_IDENTITY_MISSING_OR_CONFLICTED")
    if candidate_instrument_mismatch: reasons.append("CANDIDATE_INSTRUMENT_MISMATCH_ACROSS_LESSONS")
    if not side_contract_ready: reasons.append("CANDIDATE_SIDE_CONTRACT_INCOMPLETE")
    if not l55_ready: reasons.append("LESSON_55_AUDIT_NOT_READY")
    if not l40_ready: reasons.append("LESSON_40_DOMAIN_ROLLUP_NOT_READY")
    if non_neutral_domain_count < 3: reasons.append("INSUFFICIENT_NON_NEUTRAL_EVIDENCE_DOMAINS")
    if mixed_domains: reasons.append("WITHIN_DOMAIN_CONFLICT")
    if supporting_domains and contradicting_domains: reasons.append("CROSS_DOMAIN_CONFLICT")
    return {**_base(60, "available" if ready else "partial", now),
            "source_id": "storm_genesis_lesson_60_coordinator",
            "source_ids": ["storm_genesis_lesson_60_coordinator"],
            "evidence_ids": ["lesson60:stage-audit"], "role": "non_voting_stage_coordinator",
            "required_lessons": 59, "missing_lessons": missing, "partial_lessons": partial,
            "invalid_lessons": sorted(set(invalid)), "invalid_identity_lessons": sorted(set(invalid_identity_lessons)), "lessons_without_source_identity": no_source,
            "lessons_without_evidence_identity": no_evidence,
            "overlap_audit": {"evidence_overlaps": overlaps, "event_overlaps": event_overlaps},
            "lesson_55_audit_ready": l55_ready, "audit_ready": ready, "reason_codes": reasons,
            "candidate_side": next(iter(set(candidate_sides.values()))) if len(set(candidate_sides.values())) == 1 else None,
            "candidate_side_by_lesson": {str(k): v for k, v in sorted(candidate_sides.items())},
            "candidate_instrument_id": next(iter(set(candidate_instruments.values()))) if len(set(candidate_instruments.values())) == 1 else None,
            "candidate_instrument_by_lesson": {str(k): v for k, v in sorted(candidate_instruments.items())},
            "invalid_candidate_side_lessons": sorted(set(invalid_candidate_side_lessons)),
            "invalid_candidate_instrument_lessons": sorted(set(invalid_candidate_instrument_lessons)),
            "candidate_side_contract_ready": side_contract_ready,
            "lesson_40_vote_ready": l40_ready, "domain_votes": domain_votes,
            "supporting_domains": supporting_domains, "contradicting_domains": contradicting_domains,
            "mixed_domains": mixed_domains, "non_neutral_domain_count": non_neutral_domain_count,
            "directional_domain_vote_count": non_neutral_domain_count,
            "directional_domain_vote_count_is_legacy_alias": True,
            "ballot_lesson_ids": ballot_lesson_ids,
            "neutral_or_unknown_lesson_ids": neutral_or_unknown_lesson_ids,
            "consensus_vote": rolled_vote, "vote_ready": vote_ready,
            "consensus_semantics": "candidate_evidence_support_not_bullish_bearish_or_trade_approval",
            "voting_scope": "lesson40_domain_ballots_plus_lessons_41_43_44",
            "ballot_semantics": "candidate_evidence_support_or_contradiction_not_a_long_short_market_direction",
            "non_voting_lessons": [12, 15, 20, 24, 25, 26, 30, 35, 40, 42, 45,
                                  46, 47, 48, 49, 50, 51, 52, 53, 54, 55,
                                  56, 57, 58, 59],
            "genesis_score": None, "verdict": "UNKNOWN"}


def run_lessons_56_to_60(payload: dict, *, observed_at_ms: int) -> dict:
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"status": "invalid_request", "mode": "SHADOW_ONLY", "lessons": {},
                "genesis_score": None, "verdict": "UNKNOWN", "real_orders_enabled": False}
    articles56 = audit_news_articles(payload.get("articles"), observed_at_ms=now,
                                     feed_metadata=payload.get("feed_metadata", {}),
                                     policy=payload.get("article_policy", {}))
    rows56 = articles56.get("articles", [])
    lesson57 = map_news_assets(rows56, target_asset=payload.get("target_asset"),
                               alias_registry=payload.get("asset_alias_registry", {}), observed_at_ms=now)
    lesson58 = cluster_syndicated_articles(rows56, observed_at_ms=now,
                                           policy=payload.get("syndication_policy", {}))
    # A BTC candle window must never be attributed to an unrelated ETH headline.
    mapped_article_ids = {
        row.get("article_id") for row in lesson57.get("mappings", [])
        if isinstance(row, dict) and row.get("asset_id") == payload.get("target_asset")
    }
    asset_articles = [row for row in rows56 if row.get("article_id") in mapped_article_ids]
    lesson59 = measure_closed_bar_news_reaction(asset_articles, payload.get("closed_bars", []),
                                                observed_at_ms=now, policy=payload.get("reaction_policy", {}))
    results = payload.get("lesson_results_1_to_55")
    combined = dict(results) if isinstance(results, dict) else {}
    for num, item in ((56, articles56), (57, lesson57), (58, lesson58), (59, lesson59)):
        combined[str(num)] = {"result": item, "status": item.get("status"),
                              "source_id": item.get("source_id"), "source_ids": item.get("source_ids", []),
                              "observed_at_ms": item.get("observed_at_ms"),
                              "available_at_ms": item.get("available_at_ms"),
                              "evidence_ids": item.get("evidence_ids", []),
                              "event_ids": item.get("event_ids", [])}
    lesson60 = coordinate_lessons_1_to_59(combined, observed_at_ms=now)
    lessons = {"56": articles56, "57": lesson57, "58": lesson58, "59": lesson59, "60": lesson60}
    return {"version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY", "read_only": True,
            "lessons": lessons, "audit_ready": lesson60["audit_ready"],
            "genesis_score": None, "verdict": "UNKNOWN", "real_orders_enabled": False,
            "affects_radar_membership": False, "affects_radar_order": False,
            "affects_radar_rank": False}
