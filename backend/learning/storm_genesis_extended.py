"""Executable, read-only evidence adapters for Storm Genesis lessons 16-19.

Lesson 16: timestamped news and macro-event risk.
Lesson 17: source-balanced crowd sentiment with bot/concentration controls.
Lesson 18: announced token unlock/emission/vesting/burn schedule.
Lesson 19: hypothetical order-book execution-cost and depth estimation.

Lesson 20 is the cross-lesson coordinator in storm_genesis_consensus.py.
These lessons never send orders, alter Radar, or produce a calibrated score.
"""
from __future__ import annotations

import math
from statistics import median
from typing import Any

VERSION = "storm-genesis-extended-v1"


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _int(value: Any, *, positive: bool = True) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        result = value
    elif isinstance(value, str) and value.strip():
        try:
            result = int(value.strip(), 10)
        except (TypeError, ValueError, OverflowError):
            return None
    elif isinstance(value, float) and math.isfinite(value) and value.is_integer():
        result = int(value)
    else:
        return None
    if positive and result <= 0:
        return None
    if not positive and result < 0:
        return None
    return result


def _num(value: Any, *, minimum: float | None = None,
         maximum: float | None = None) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(result):
        return None
    if minimum is not None and result < minimum:
        return None
    if maximum is not None and result > maximum:
        return None
    return result


def _strings(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return sorted({item.strip() for item in value
                   if isinstance(item, str) and item.strip()})


def _feed_metadata(value: Any, observed_at_ms: int) -> dict:
    if not isinstance(value, dict):
        return {"valid": False, "reason": "feed_metadata_required"}
    source = _text(value.get("source_id"))
    feed_observed = _int(value.get("observed_at_ms"))
    available = _int(value.get("available_at_ms"))
    coverage_start = _int(value.get("coverage_start_ms"))
    coverage_end = _int(value.get("coverage_end_ms"))
    valid = (
        source is not None and feed_observed is not None and available is not None
        and feed_observed <= observed_at_ms and available <= observed_at_ms
        and available >= feed_observed
        and (coverage_start is None or coverage_start <= observed_at_ms)
        and (coverage_end is None or coverage_end <= observed_at_ms)
        and (coverage_start is None or coverage_end is None
             or coverage_end >= coverage_start)
    )
    return {
        "valid": valid, "source_id": source,
        "observed_at_ms": feed_observed, "available_at_ms": available,
        "coverage_start_ms": coverage_start, "coverage_end_ms": coverage_end,
        "reason": None if valid else "feed_source_or_point_in_time_metadata_invalid",
    }


def _base(lesson: int, status: str, observed_at_ms: int | None) -> dict:
    return {
        "version": VERSION, "lesson": lesson, "status": status,
        "score": None, "stance": "unknown",
        "observed_at_ms": observed_at_ms,
        "available_at_ms": None, "source_id": None, "source_ids": [],
        "evidence_ids": [], "event_ids": [],
        "read_only": True, "real_orders_enabled": False,
    }


def analyze_news_event_risk(
    events: Any, *, observed_at_ms: int, feed_metadata: dict,
    feed_complete: bool, max_age_ms: int | None = None,
    material_severity_min: int = 4,
) -> dict:
    """Analyze structured, already-classified news events without NLP claims.

    A future event_time_ms is allowed only as a scheduled event already published
    and available by observed_at_ms. source_group is caller-declared provenance;
    the function does not independently authenticate publishers or event truth.
    """
    now = _int(observed_at_ms)
    minimum_severity = _int(material_severity_min)
    age_limit = _int(max_age_ms) if max_age_ms is not None else None
    if (now is None or not isinstance(events, (list, tuple))
            or not isinstance(feed_complete, bool)
            or minimum_severity is None or minimum_severity > 5
            or age_limit is None):
        return {**_base(16, "invalid_request", now),
                "reason": "invalid_news_input_or_policy"}
    feed = _feed_metadata(feed_metadata, now)
    if not feed["valid"]:
        return {**_base(16, "invalid_data", now),
                "reason": feed["reason"]}

    rejected = {"malformed": 0, "future_or_unavailable": 0,
                "stale": 0, "conflicting_event_id": 0,
                "conflicting_source_group": 0}
    events_by_id: dict[str, dict] = {}
    conflicted_event_ids: set[str] = set()
    source_ids = {feed["source_id"]}
    source_groups_by_event: dict[str, set[str]] = {}
    source_group_by_event_source: dict[tuple[str, str], str] = {}
    for raw in events:
        if not isinstance(raw, dict):
            rejected["malformed"] += 1
            continue
        event_id, source_id = _text(raw.get("event_id")), _text(raw.get("source_id"))
        source_group = _text(raw.get("source_group"))
        asset_ids = sorted(set(_strings(raw.get("asset_ids"))))
        category, direction = _text(raw.get("category")), raw.get("impact_direction")
        severity = _int(raw.get("severity"))
        published = _int(raw.get("published_at_ms"))
        available = _int(raw.get("available_at_ms"))
        event_time = _int(raw.get("event_time_ms"))
        if (event_id is None or source_id is None or source_group is None
                or not asset_ids or category is None
                or direction not in ("bullish", "bearish", "neutral", "unknown")
                or severity is None or severity > 5
                or published is None or available is None or event_time is None):
            rejected["malformed"] += 1
            continue
        if (published > available or available > now or published > now
                or published > feed["observed_at_ms"]
                or available > feed["available_at_ms"]):
            rejected["future_or_unavailable"] += 1
            continue
        if now - published > age_limit:
            rejected["stale"] += 1
            continue
        signature = (tuple(asset_ids), category, direction, severity, event_time)
        if event_id in conflicted_event_ids:
            continue
        previous = events_by_id.get(event_id)
        if previous is not None:
            if previous["signature"] != signature:
                rejected["conflicting_event_id"] += 1
                events_by_id.pop(event_id, None)
                source_groups_by_event.pop(event_id, None)
                conflicted_event_ids.add(event_id)
                continue
            source_key = (event_id, source_id)
            previous_group = source_group_by_event_source.get(source_key)
            if previous_group is not None and previous_group != source_group:
                rejected["conflicting_source_group"] += 1
                # Provenance conflict invalidates this event's corroboration as
                # a whole; do not retain a previously corroborated row.
                events_by_id.pop(event_id, None)
                source_groups_by_event.pop(event_id, None)
                conflicted_event_ids.add(event_id)
                continue
            source_group_by_event_source[source_key] = source_group
            if event_id in source_groups_by_event:
                source_groups_by_event[event_id].add(source_group)
                previous["source_ids"].add(source_id)
            continue
        source_group_by_event_source[(event_id, source_id)] = source_group
        events_by_id[event_id] = {
            "event_id": event_id, "asset_ids": asset_ids, "category": category,
            "impact_direction": direction, "severity": severity,
            "published_at_ms": published, "available_at_ms": available,
            "event_time_ms": event_time, "signature": signature,
            "source_ids": {source_id},
        }
        source_groups_by_event[event_id] = {source_group}
        source_ids.add(source_id)

    # Rebuild provenance from surviving event rows only. A source whose
    # event was removed after a provenance conflict must not remain in the
    # evidence source list merely because it was accepted earlier in the loop.
    source_ids = {feed["source_id"]} | {
        source_id
        for event in events_by_id.values()
        for source_id in event["source_ids"]
    }
    normalized = []
    asset_index: dict[str, list[str]] = {}
    for event_id, event in sorted(events_by_id.items()):
        groups = sorted(source_groups_by_event.get(event_id, set()))
        row = {key: value for key, value in event.items() if key not in ("signature", "source_ids")}
        row["corroborating_source_groups"] = groups
        row["source_count"] = len(event["source_ids"])
        row["independent_source_group_count"] = len(groups)
        row["corroborated"] = len(groups) >= 2
        row["material_by_configured_severity"] = event["severity"] >= minimum_severity
        normalized.append(row)
        for asset in event["asset_ids"]:
            asset_index.setdefault(asset, []).append(event_id)

    complete = feed_complete and not any(rejected.values())
    status = "available" if complete else "partial"
    result = {
        **_base(16, status, feed["observed_at_ms"]),
        "feed_complete": feed_complete, "feed_metadata_valid": True,
        "available_at_ms": feed["available_at_ms"],
        "source_id": feed["source_id"], "source_ids": sorted(source_ids),
        "events": normalized, "event_count": len(normalized),
        "event_ids": sorted(events_by_id),
        "evidence_ids": [f"news:{event_id}" for event_id in sorted(events_by_id)],
        "assets": {asset: sorted(ids) for asset, ids in sorted(asset_index.items())},
        "corroborated_event_ids": sorted(
            event_id for event_id, groups in source_groups_by_event.items()
            if len(groups) >= 2),
        "uncorroborated_event_ids": sorted(
            event_id for event_id, groups in source_groups_by_event.items()
            if len(groups) < 2),
        "material_event_ids": sorted(
            row["event_id"] for row in normalized
            if row["material_by_configured_severity"]),
        "rejected": rejected,
        "future_scheduled_events_allowed": True,
        "source_authenticity_cryptographically_proven": False,
        "news_text_or_headline_truth_independently_verified": False,
        "directional_trade_signal": False,
    }
    if not normalized and not feed_complete:
        result["status"] = "partial"
    return result


def analyze_crowd_sentiment(
    observations: Any, *, observed_at_ms: int, feed_metadata: dict,
    feed_complete: bool, policy: dict,
) -> dict:
    """Aggregate social/crowd readings once per declared independent source group."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) \
            or not isinstance(feed_complete, bool) or not isinstance(policy, dict):
        return {**_base(17, "invalid_request", now),
                "reason": "invalid_sentiment_input"}
    required = {
        "min_source_groups": _int(policy.get("min_source_groups")),
        "min_unique_authors": _int(policy.get("min_unique_authors")),
        "max_age_ms": _int(policy.get("max_age_ms")),
        "max_source_concentration": _num(policy.get("max_source_concentration"), minimum=0.0, maximum=1.0),
        "max_bot_fraction": _num(policy.get("max_bot_fraction"), minimum=0.0, maximum=1.0),
        "bullish_threshold": _num(policy.get("bullish_threshold"), minimum=-1.0, maximum=1.0),
        "bearish_threshold": _num(policy.get("bearish_threshold"), minimum=-1.0, maximum=1.0),
    }
    if (any(value is None for value in required.values())
            or required["min_source_groups"] < 2
            or required["bullish_threshold"] <= required["bearish_threshold"]):
        return {**_base(17, "invalid_request", now),
                "reason": "sentiment_policy_must_define_valid_thresholds"}
    feed = _feed_metadata(feed_metadata, now)
    if not feed["valid"]:
        return {**_base(17, "invalid_data", now), "reason": feed["reason"]}

    rejected = {"malformed": 0, "future_or_unavailable": 0,
                "stale": 0, "duplicate_conflict": 0,
                "conflicting_source_group": 0}
    rows_by_id: dict[str, dict] = {}
    conflicted_observation_ids: set[str] = set()
    source_group_by_asset_source: dict[tuple[str, str], str] = {}
    conflicted_asset_sources: set[tuple[str, str]] = set()
    source_ids = {feed["source_id"]}
    for raw in observations:
        if not isinstance(raw, dict):
            rejected["malformed"] += 1
            continue
        obs_id = _text(raw.get("observation_id"))
        asset = _text(raw.get("asset_id"))
        source = _text(raw.get("source_id"))
        group = _text(raw.get("source_group"))
        stamp = _int(raw.get("observed_at_ms"))
        available = _int(raw.get("available_at_ms"))
        sentiment = _num(raw.get("sentiment_score"), minimum=-1.0, maximum=1.0)
        samples = _int(raw.get("sample_count"))
        authors = _int(raw.get("unique_author_count"))
        bots = _num(raw.get("bot_fraction"), minimum=0.0, maximum=1.0)
        if (None in (obs_id, asset, source, group, stamp, available, sentiment,
                     samples, authors, bots) or authors > samples):
            rejected["malformed"] += 1
            continue
        if (stamp > available or available > now or stamp > now
                or stamp > feed["observed_at_ms"]
                or available > feed["available_at_ms"]):
            rejected["future_or_unavailable"] += 1
            continue
        if now - stamp > required["max_age_ms"]:
            rejected["stale"] += 1
            continue
        event_ids = sorted(set(_strings(raw.get("event_ids"))))
        # An observation ID must bind both its provenance and its event links.
        # Otherwise a reused ID could silently hide a conflicting source/event map.
        signature = (asset, source, group, stamp, available, sentiment,
                     samples, authors, bots, tuple(event_ids))
        if obs_id in conflicted_observation_ids:
            continue
        previous = rows_by_id.get(obs_id)
        if previous is not None:
            if previous["signature"] != signature:
                rejected["duplicate_conflict"] += 1
                rows_by_id.pop(obs_id, None)
                conflicted_observation_ids.add(obs_id)
                # A reused observation ID with changed provenance or event links
                # compromises both the original and conflicting provider/asset
                # claims. Purge their rows and force asset-level abstention.
                conflicted_asset_sources.add(
                    (previous["asset_id"], previous["source_id"])
                )
                conflicted_asset_sources.add((asset, source))
            continue
        source_key = (asset, source)
        if source_key in conflicted_asset_sources:
            rejected["conflicting_source_group"] += 1
            continue
        previous_group = source_group_by_asset_source.get(source_key)
        if previous_group is not None and previous_group != group:
            rejected["conflicting_source_group"] += 1
            conflicted_asset_sources.add(source_key)
            source_group_by_asset_source.pop(source_key, None)
            for existing_id, existing_row in list(rows_by_id.items()):
                if (existing_row["asset_id"], existing_row["source_id"]) == source_key:
                    rows_by_id.pop(existing_id, None)
            continue
        source_group_by_asset_source[source_key] = group
        rows_by_id[obs_id] = {
            "observation_id": obs_id, "asset_id": asset, "source_id": source,
            "source_group": group, "observed_at_ms": stamp,
            "available_at_ms": available, "sentiment": sentiment,
            "sample_count": samples, "unique_author_count": authors,
            "bot_fraction": bots, "signature": signature,
            "event_ids": event_ids,
        }
        source_ids.add(source)

    # Provenance is derived from the rows that survive all conflict checks;
    # a provider purged after source-group relabeling is not evidence provenance.
    source_ids = {feed["source_id"]} | {
        row["source_id"] for row in rows_by_id.values()
    }
    by_asset: dict[str, list[dict]] = {}
    for row in rows_by_id.values():
        by_asset.setdefault(row["asset_id"], []).append(row)
    for asset, _source in conflicted_asset_sources:
        by_asset.setdefault(asset, [])

    summaries = {}
    evidence_ids, event_ids = [], set()
    for asset, rows in sorted(by_asset.items()):
        by_group: dict[str, list[dict]] = {}
        for row in rows:
            by_group.setdefault(row["source_group"], []).append(row)
            event_ids.update(row["event_ids"])
            evidence_ids.append(f"sentiment:{row['observation_id']}")
        group_scores = [median(item["sentiment"] for item in group_rows)
                        for group_rows in by_group.values()]
        sentiment = median(group_scores) if group_scores else None
        # Repeated snapshots from one declared source group must not inflate
        # sample counts, author counts, or dilute the reported bot fraction.
        group_sample_counts = {
            group: max(row["sample_count"] for row in group_rows)
            for group, group_rows in by_group.items()
        }
        total_samples = sum(group_sample_counts.values())
        group_author_counts = {
            group: max(row["unique_author_count"] for row in group_rows)
            for group, group_rows in by_group.items()
        }
        # Provider-level unique-author counts cannot be added across groups:
        # the same person may appear on multiple sources. Their maximum is the
        # conservative lower bound on the cross-source unique-author union.
        reported_author_count_sum = sum(group_author_counts.values())
        conservative_unique_author_lower_bound = (
            max(group_author_counts.values()) if group_author_counts else 0
        )
        group_bot_fractions = {
            group: median(row["bot_fraction"] for row in group_rows)
            for group, group_rows in by_group.items()
        }
        concentration = (
            max(group_sample_counts.values()) / total_samples if total_samples else None)
        bot_fraction = (
            sum(group_bot_fractions[group] * group_sample_counts[group]
                for group in by_group) / total_samples if total_samples else None)
        group_count = len(by_group)
        enough_groups = group_count >= required["min_source_groups"]
        enough_authors = (
            conservative_unique_author_lower_bound >= required["min_unique_authors"]
        )
        concentration_ok = concentration is not None and concentration <= required["max_source_concentration"]
        bot_ok = bot_fraction is not None and bot_fraction <= required["max_bot_fraction"]
        source_provenance_conflict = any(
            conflicted_asset == asset for conflicted_asset, _source in conflicted_asset_sources
        )
        valid = (enough_groups and enough_authors and concentration_ok and bot_ok
                 and not source_provenance_conflict)
        if not valid:
            stance = "unknown"
        elif sentiment >= required["bullish_threshold"]:
            stance = "supports"
        elif sentiment <= required["bearish_threshold"]:
            stance = "contradicts"
        else:
            stance = "neutral"
        summaries[asset] = {
            "status": "available" if valid else "partial",
            "source_group_count": group_count,
            "source_provenance_conflict": source_provenance_conflict,
            "reported_source_unique_author_count_sum": reported_author_count_sum,
            "conservative_unique_author_count_lower_bound": conservative_unique_author_lower_bound,
            "author_count_aggregation": "sum_of_group_maxima_reported_only; gate_uses_max_group_count_as_lower_bound",
            "cross_source_author_deduplicated": False,
            "sample_count_total": total_samples,
            "sample_count_aggregation": "sum_of_group_maxima",
            "bot_fraction_aggregation": "sample_weighted_median_per_source_group",
            "median_source_balanced_sentiment": sentiment,
            "source_concentration": concentration,
            "weighted_bot_fraction": bot_fraction,
            "source_concentration_ok": concentration_ok,
            "bot_fraction_ok": bot_ok,
            "stance": stance,
            "observation_ids": sorted(row["observation_id"] for row in rows),
        }

    all_assets_valid = bool(summaries) and all(
        item["status"] == "available" for item in summaries.values())
    status = "available" if feed_complete and not any(rejected.values()) and all_assets_valid else "partial"
    return {
        **_base(17, status, feed["observed_at_ms"]),
        "available_at_ms": feed["available_at_ms"],
        "source_id": feed["source_id"], "source_ids": sorted(source_ids),
        "feed_complete": feed_complete, "asset_summaries": summaries,
        "evidence_ids": sorted(evidence_ids), "event_ids": sorted(event_ids),
        "rejected": rejected,
        "aggregation": "median_of_source_group_medians_equal_group_weight",
        "raw_social_posts_used": False,
        "source_authenticity_cryptographically_proven": False,
        "score": None,
    }


def analyze_token_supply_schedule(
    events: Any, *, observed_at_ms: int, feed_metadata: dict,
    schedule_complete: bool, policy: dict,
) -> dict:
    """Measure announced supply events; unlocks are not treated as actual selling."""
    now = _int(observed_at_ms)
    if (now is None or not isinstance(events, (list, tuple))
            or not isinstance(schedule_complete, bool) or not isinstance(policy, dict)):
        return {**_base(18, "invalid_request", now),
                "reason": "invalid_supply_schedule_input"}
    lookback = _int(policy.get("lookback_ms"))
    lookahead = _int(policy.get("lookahead_ms"))
    if lookback is None or lookahead is None:
        return {**_base(18, "invalid_request", now),
                "reason": "explicit_supply_lookback_and_lookahead_required"}
    feed = _feed_metadata(feed_metadata, now)
    if not feed["valid"]:
        return {**_base(18, "invalid_data", now), "reason": feed["reason"]}

    rejected = {"malformed": 0, "future_or_unavailable": 0,
                "outside_window": 0, "conflicting_event_id": 0}
    normalized: dict[str, dict] = {}
    conflicted_event_ids: set[str] = set()
    source_ids = {feed["source_id"]}
    for raw in events:
        if not isinstance(raw, dict):
            rejected["malformed"] += 1
            continue
        event_id, asset, source = (
            _text(raw.get("event_id")), _text(raw.get("asset_id")),
            _text(raw.get("source_id")))
        event_type = raw.get("event_type")
        event_time = _int(raw.get("event_time_ms"))
        published, available = _int(raw.get("published_at_ms")), _int(raw.get("available_at_ms"))
        amount = _num(raw.get("amount"), minimum=0.0)
        circulating = _num(raw.get("circulating_supply_before"), minimum=0.0)
        amount_unit, supply_unit = _text(raw.get("amount_unit")), _text(raw.get("supply_unit"))
        if (event_id is None or asset is None or source is None
                or event_type not in ("unlock", "vesting", "emission", "burn")
                or event_time is None or published is None or available is None
                or amount is None or amount <= 0 or circulating is None or circulating <= 0
                or amount_unit is None or amount_unit != supply_unit):
            rejected["malformed"] += 1
            continue
        if (published > available or available > now or published > now
                or published > feed["observed_at_ms"]
                or available > feed["available_at_ms"]):
            rejected["future_or_unavailable"] += 1
            continue
        if event_time < now - lookback or event_time > now + lookahead:
            rejected["outside_window"] += 1
            continue
        pct = amount / circulating * 100.0
        if not math.isfinite(pct) or pct <= 0:
            # A positive event that rounds/underflows to zero is not a valid
            # measured percentage; abstain instead of silently hiding supply risk.
            rejected["malformed"] += 1
            continue
        signature = (asset, event_type, event_time, amount, circulating, amount_unit)
        if event_id in conflicted_event_ids:
            continue
        previous = normalized.get(event_id)
        if previous is not None:
            if previous["signature"] != signature:
                rejected["conflicting_event_id"] += 1
                normalized.pop(event_id, None)
                conflicted_event_ids.add(event_id)
            else:
                previous["source_ids"].add(source)
                source_ids.add(source)
            continue
        normalized[event_id] = {
            "event_id": event_id, "asset_id": asset, "source_id": source,
            "event_type": event_type, "event_time_ms": event_time,
            "published_at_ms": published, "available_at_ms": available,
            "amount": amount, "circulating_supply_before": circulating,
            "unit": amount_unit, "pct_of_circulating": pct,
            "signature": signature, "source_ids": {source},
        }
        source_ids.add(source)

    asset_totals: dict[str, dict] = {}
    evidence_ids = []
    for event_id, row in sorted(normalized.items()):
        item = asset_totals.setdefault(row["asset_id"], {
            "announced_release_pct": 0.0, "announced_burn_pct": 0.0,
            "event_ids": [], "unit": row["unit"],
        })
        if item["unit"] != row["unit"]:
            rejected["malformed"] += 1
            continue
        total_key = ("announced_burn_pct" if row["event_type"] == "burn"
                     else "announced_release_pct")
        next_total = item[total_key] + row["pct_of_circulating"]
        if not math.isfinite(next_total):
            rejected["malformed"] += 1
            continue
        item[total_key] = next_total
        item["event_ids"].append(event_id)
        evidence_ids.append(f"supply:{event_id}")

    clean = not any(rejected.values())
    status = "available" if schedule_complete and clean else "partial"
    rows = [{
        key: value for key, value in row.items()
        if key not in ("signature", "source_ids")
    } | {"source_ids": sorted(row["source_ids"])}
        for _, row in sorted(normalized.items())
    ]
    return {
        **_base(18, status, feed["observed_at_ms"]),
        "available_at_ms": feed["available_at_ms"],
        "source_id": feed["source_id"], "source_ids": sorted(source_ids),
        "schedule_complete": schedule_complete, "events": rows,
        "asset_totals": asset_totals,
        "event_ids": sorted(normalized), "evidence_ids": evidence_ids,
        "rejected": rejected,
        "future_announced_events_allowed": True,
        "unlock_or_vesting_is_not_proof_of_selling": True,
        "event_execution_is_not_verified": True,
        "asset_total_percentage_semantics": (
            "sum_of_event_level_percentages_each_using_its_own_pre_event_circulating_supply;"
            "not_a_single_cumulative_supply_ratio"
        ),
    }


def _sweep_book(levels: Any, quote_notional: float, *, buy: bool) -> dict:
    if not isinstance(levels, (list, tuple)) or not levels:
        return {"status": "insufficient_depth", "vwap": None, "filled_quote": 0.0}
    parsed = []
    for row in levels:
        if not isinstance(row, dict):
            return {"status": "invalid_book", "vwap": None, "filled_quote": 0.0}
        price = _num(row.get("price"), minimum=0.0)
        quantity = _num(row.get("quantity_base"), minimum=0.0)
        if price is None or price <= 0 or quantity is None or quantity <= 0:
            return {"status": "invalid_book", "vwap": None, "filled_quote": 0.0}
        parsed.append((price, quantity))
    prices = [row[0] for row in parsed]
    if (any(prices[i] >= prices[i+1] for i in range(len(prices)-1)) if buy
            else any(prices[i] <= prices[i+1] for i in range(len(prices)-1))):
        return {"status": "invalid_book_order", "vwap": None, "filled_quote": 0.0}
    remaining = quote_notional
    quote_filled = 0.0
    base_filled = 0.0
    for price, quantity in parsed:
        level_quote = price * quantity
        if not math.isfinite(level_quote) or level_quote <= 0:
            return {"status": "invalid_book", "vwap": None,
                    "filled_quote": quote_filled, "reason": "level_quote_notional_overflow"}
        take_quote = min(remaining, level_quote)
        take_base = take_quote / price
        quote_filled += take_quote
        base_filled += take_base
        remaining -= take_quote
        if (not math.isfinite(quote_filled) or not math.isfinite(base_filled)
                or not math.isfinite(remaining)):
            return {"status": "invalid_book", "vwap": None,
                    "filled_quote": None, "reason": "sweep_accumulator_overflow"}
        if remaining <= max(1e-10, quote_notional * 1e-12):
            remaining = 0.0
            break
    if remaining > max(1e-8, quote_notional * 1e-9) or base_filled <= 0:
        return {"status": "insufficient_depth", "vwap": None,
                "filled_quote": quote_filled, "remaining_quote": remaining}
    vwap = quote_filled / base_filled
    if not math.isfinite(vwap) or vwap <= 0:
        return {"status": "invalid_book", "vwap": None, "filled_quote": quote_filled}
    return {"status": "available", "vwap": vwap,
            "filled_quote": quote_filled, "base_quantity": base_filled}


def estimate_execution_cost(
    book_snapshot: dict, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Estimate hypothetical two-sided taker cost from a timestamped order book.

    This is an execution-feasibility diagnostic only. It does not submit or stage
    an order and cannot alter the candidate list or its ranking.
    """
    now = _int(observed_at_ms)
    if now is None or not isinstance(book_snapshot, dict) or not isinstance(policy, dict):
        return {**_base(19, "invalid_request", now),
                "reason": "book_snapshot_and_policy_required"}
    target = _num(policy.get("target_notional_quote"), minimum=0.0)
    fee = _num(policy.get("taker_fee_bps"), minimum=0.0)
    max_cost = _num(policy.get("max_round_trip_cost_bps"), minimum=0.0)
    max_age = _int(policy.get("max_age_ms"))
    expected_instrument = _text(policy.get("expected_instrument_id"))
    expected_quote = _text(policy.get("expected_quote_currency"))
    if (target is None or target <= 0 or fee is None or max_cost is None
            or max_age is None or expected_instrument is None or expected_quote is None):
        return {**_base(19, "invalid_request", now),
                "reason": "explicit_notional_cost_and_market_identity_policy_required"}

    source = _text(book_snapshot.get("source_id"))
    snapshot_id = _text(book_snapshot.get("snapshot_id"))
    instrument = _text(book_snapshot.get("instrument_id"))
    quote = _text(book_snapshot.get("quote_currency"))
    stamp = _int(book_snapshot.get("timestamp_ms"))
    available = _int(book_snapshot.get("available_at_ms"))
    if (source is None or snapshot_id is None or instrument is None or quote is None
            or stamp is None or available is None or stamp > now
            or available > now or available < stamp
            or now - stamp > max_age
            or instrument != expected_instrument
            or quote != expected_quote):
        return {**_base(19, "invalid_data", now),
                "reason": "book_identity_or_point_in_time_metadata_invalid"}
    bids, asks = book_snapshot.get("bids"), book_snapshot.get("asks")
    if not isinstance(bids, (list, tuple)) or not isinstance(asks, (list, tuple)) \
            or not bids or not asks:
        return {**_base(19, "insufficient_data", now),
                "reason": "both_sides_of_order_book_required"}
    top_bid = _num(bids[0].get("price"), minimum=0.0) if isinstance(bids[0], dict) else None
    top_ask = _num(asks[0].get("price"), minimum=0.0) if isinstance(asks[0], dict) else None
    if top_bid is None or top_ask is None or top_bid <= 0 or top_ask <= top_bid:
        return {**_base(19, "invalid_data", now),
                "reason": "crossed_or_invalid_best_bid_ask"}
    mid = (top_bid + top_ask) / 2.0
    if not math.isfinite(mid) or mid <= 0:
        return {**_base(19, "invalid_data", now), "reason": "invalid_mid_price"}

    buy = _sweep_book(asks, target, buy=True)
    sell = _sweep_book(bids, target, buy=False)
    if buy["status"] != "available" or sell["status"] != "available":
        return {
            **_base(19, "partial", now),
            "available_at_ms": available, "source_id": source,
            "source_ids": [source],
            "instrument_id": instrument, "quote_currency": quote,
            "target_notional_quote": target,
            "buy_depth_status": buy["status"], "sell_depth_status": sell["status"],
            "buy_filled_quote": buy.get("filled_quote", 0.0),
            "sell_filled_quote": sell.get("filled_quote", 0.0),
            "execution_gate": "blocked_insufficient_or_invalid_depth",
            "snapshot_id": snapshot_id,
        }
    spread_bps = (top_ask - top_bid) / mid * 10_000.0
    buy_slippage = (buy["vwap"] - mid) / mid * 10_000.0
    sell_slippage = (mid - sell["vwap"]) / mid * 10_000.0
    values = (spread_bps, buy_slippage, sell_slippage)
    if any(not math.isfinite(item) or item < -1e-8 for item in values):
        return {**_base(19, "invalid_data", now),
                "reason": "non_finite_or_negative_execution_cost"}
    buy_slippage, sell_slippage = max(0.0, buy_slippage), max(0.0, sell_slippage)
    round_trip = buy_slippage + sell_slippage + 2.0 * fee
    if not math.isfinite(round_trip):
        return {**_base(19, "invalid_data", now), "reason": "execution_cost_overflow"}
    return {
        **{**_base(19, "available", stamp),
           "stance": "supports" if round_trip <= max_cost else "contradicts"},
        "available_at_ms": available, "source_id": source, "source_ids": [source],
        "evidence_ids": [f"orderbook:{snapshot_id}"],
        "instrument_id": instrument, "quote_currency": quote,
        "snapshot_id": snapshot_id, "book_timestamp_ms": stamp,
        "target_notional_quote": target, "mid_price": mid,
        "spread_bps": spread_bps,
        "buy_vwap": buy["vwap"], "sell_vwap": sell["vwap"],
        "buy_slippage_bps": buy_slippage, "sell_slippage_bps": sell_slippage,
        "taker_fee_bps_each_side": fee,
        "estimated_round_trip_cost_bps": round_trip,
        "max_round_trip_cost_bps": max_cost,
        "execution_gate": "within_configured_cost" if round_trip <= max_cost else "exceeds_configured_cost",
        "round_trip_within_policy": round_trip <= max_cost,
        "stance_semantics": "execution_feasibility_only",
        "hypothetical_only": True, "order_submitted": False,
    }


def run_lessons_16_to_19(payload: dict, *, observed_at_ms: int) -> dict:
    """Run all four extensions without manufacturing absent source metadata."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"status": "invalid_request", "lessons": {}}
    news_payload = payload.get("news_payload")
    if not isinstance(news_payload, dict):
        news_payload = {}
    sentiment_payload = payload.get("sentiment_payload")
    if not isinstance(sentiment_payload, dict):
        sentiment_payload = {}
    supply_payload = payload.get("supply_payload")
    if not isinstance(supply_payload, dict):
        supply_payload = {}
    execution_payload = payload.get("execution_payload")
    if not isinstance(execution_payload, dict):
        execution_payload = {}
    def not_supplied(lesson_id: int) -> dict:
        return {
            **_base(lesson_id, "not_evaluated", now),
            "reason": "source_payload_not_supplied",
        }

    lessons = {
        "16": not_supplied(16) if not news_payload else analyze_news_event_risk(
            news_payload.get("events", []), observed_at_ms=now,
            feed_metadata=news_payload.get("feed_metadata"),
            feed_complete=news_payload.get("feed_complete", False),
            max_age_ms=news_payload.get("max_age_ms"),
            material_severity_min=news_payload.get("material_severity_min", 4),
        ),
        "17": not_supplied(17) if not sentiment_payload else analyze_crowd_sentiment(
            sentiment_payload.get("observations", []), observed_at_ms=now,
            feed_metadata=sentiment_payload.get("feed_metadata"),
            feed_complete=sentiment_payload.get("feed_complete", False),
            policy=sentiment_payload.get("policy", {}),
        ),
        "18": not_supplied(18) if not supply_payload else analyze_token_supply_schedule(
            supply_payload.get("events", []), observed_at_ms=now,
            feed_metadata=supply_payload.get("feed_metadata"),
            schedule_complete=supply_payload.get("schedule_complete", False),
            policy=supply_payload.get("policy", {}),
        ),
        "19": not_supplied(19) if not execution_payload else estimate_execution_cost(
            execution_payload.get("book_snapshot", {}),
            observed_at_ms=now, policy=execution_payload.get("policy", {}),
        ),
    }
    return {
        "version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY",
        "read_only": True, "real_orders_enabled": False,
        "lessons": lessons,
    }
