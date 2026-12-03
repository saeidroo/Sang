from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path

import zstandard

from backend.learning.storm_genesis_context import (
    analyze_cryptostruct_derivatives_archive,
)
from backend.learning.storm_genesis_lessons_36_40 import analyze_funding_pressure


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_derivatives_events(path: Path, *, expected_instrument_id: int,
                             expected_venue_fragment: str):
    """Stream a full native day file and retain only derivative context events."""
    assert path.is_file()
    assert 100_000_000 <= path.stat().st_size <= 3_000_000_000
    event_types = {5, 9, 17, 18}
    prefixes = tuple(f"[{kind},{expected_instrument_id}," for kind in event_types)
    selected = []
    with zstandard.open(path, "rt", encoding="utf-8") as stream:
        first = stream.readline()
        assert first
        header = json.loads(first)
        instrument = header.get("instrument", {})
        assert instrument.get("id") == expected_instrument_id
        assert expected_venue_fragment in str(instrument.get("exchange_code", "")).lower()
        assert str(instrument.get("type", "")).lower() in ("perpetual", "future")
        for line in stream:
            stripped = line.lstrip()
            if stripped.startswith(prefixes):
                selected.append(json.loads(stripped))
    assert selected
    observed_candidates = []
    for event in selected:
        if event[0] == 5 and len(event) >= 3:
            candidate = event[2]
        elif len(event) >= 5:
            candidate = event[4]
        else:
            continue
        if isinstance(candidate, int) and not isinstance(candidate, bool):
            observed_candidates.append(candidate)
    assert observed_candidates
    return header, selected, max(observed_candidates) + 1


def _verify_real_archive(path: Path, *, expected_instrument_id: int,
                         expected_venue_fragment: str):
    header, events, observed_at_ns = _read_derivatives_events(
        path,
        expected_instrument_id=expected_instrument_id,
        expected_venue_fragment=expected_venue_fragment,
    )
    result = analyze_cryptostruct_derivatives_archive(
        header, events,
        observed_at_ns=observed_at_ns,
        max_age_ns=100_000_000_000_000,  # 27.7h; includes the documented file margin.
    )
    counts = {
        "archive": path.name,
        "compressed_bytes": path.stat().st_size,
        "instrument": result.get("instrument_metadata"),
        "selected_event_counts": {
            str(kind): sum(row[0] == kind for row in events)
            for kind in (9, 17, 18)
        },
        "funding": result.get("funding"),
        "open_interest": result.get("open_interest"),
        "liquidation_event_count": len(result.get("liquidations", [])),
        "stream_chains": result.get("stream_chains"),
        "stream_chain_gaps": result.get("stream_chain_gaps"),
        "archive_rejected": result.get("archive_rejected"),
        "state_errors": result.get("instrument_state_error_count"),
        "status": result.get("status"),
    }
    print("REAL_DERIVATIVES_ARCHIVE", counts, flush=True)

    assert result["status"] == "available", counts
    assert result["coverage"]["all_three_streams"] is True
    assert result["funding"]["funding_interval_ms"] > 0
    assert result["open_interest"]["value"] > 0
    assert result["open_interest"]["unit"] == "contracts"
    assert result["liquidations"]
    assert result["liquidation_side_interpretation"] == "unknown_not_defined_by_source_spec"
    assert result["liquidation_price_semantics"] == "bankruptcy_price_not_execution_price"
    assert result["stream_chain_gaps"] == 0
    assert result["instrument_state_error_count"] == 0
    assert all(value == 0 for value in result["archive_rejected"].values())
    assert result["funding_conflict_count"] == 0
    assert result["score"] is None
    return result


def test_real_bybit_btcusdt_archive_contains_funding_oi_and_liquidations():
    result = _verify_real_archive(
        Path(os.environ["STORM_GENESIS_CRYPOSTRUCT_BYBIT_ARCHIVE"]),
        expected_instrument_id=2449,
        expected_venue_fragment="bybit",
    )
    assert result["instrument_metadata"]["code"] == "BTCUSDT"
    assert result["instrument_metadata"]["base_currency"] == "BTC"
    assert result["instrument_metadata"]["quote_currency"] == "USDT"


def test_real_binance_usdtm_btcusdt_archive_has_native_funding_events():
    # Binance's free daily archive contains an explicit ERROR/recovery state and
    # a funding publication-chain discontinuity. Lesson 36 validates and replays
    # the latest contiguous funding suffix, not unrelated OI/liquidation streams.
    path = Path(os.environ["STORM_GENESIS_CRYPOSTRUCT_BINANCE_ARCHIVE"])
    header, events, _ = _read_derivatives_events(
        path, expected_instrument_id=67824, expected_venue_fragment="binance",
    )
    funding = [row for row in events if row[0] == 9]
    assert header["instrument"]["code"] == "BTCUSDT"
    assert len(funding) >= 2
    assert all(len(row) >= 7 and isinstance(row[6], (list, tuple)) and len(row[6]) >= 2
               for row in funding)


def test_lesson36_replays_actual_bybit_and_binance_funding_archives():
    """Feed the same validated native archive events into Lesson 36 in percent units."""
    archives = [
        (Path(os.environ["STORM_GENESIS_CRYPOSTRUCT_BYBIT_ARCHIVE"]), 2449, "bybit"),
        (Path(os.environ["STORM_GENESIS_CRYPOSTRUCT_BINANCE_ARCHIVE"]), 67824, "binance"),
    ]
    observations = []
    archive_hashes = {}
    funding_chain_diagnostics = {}
    for path, instrument_id, venue in archives:
        header, events, observed_at_ns = _read_derivatives_events(
            path, expected_instrument_id=instrument_id,
            expected_venue_fragment=venue,
        )
        assert header["instrument"]["code"] == "BTCUSDT"
        archive_hashes[venue] = {
            "compressed_bytes": path.stat().st_size,
            "sha256": _sha256_file(path),
        }
        parsed = analyze_cryptostruct_derivatives_archive(
            header, events, observed_at_ns=observed_at_ns,
            max_age_ns=100_000_000_000_000,
        )
        # The full archive context may be partial when a venue emits an ERROR
        # state or omits a funding revision. For Lesson 36, accept only the latest
        # contiguous native funding-chain suffix; never bridge a predecessor gap.
        assert parsed.get("funding") is not None, {"venue": venue, "parsed": parsed}
        assert parsed["funding_conflict_count"] == 0
        funding_events = [item for item in events if item[0] == 9]
        contiguous_suffix = []
        funding_chain_gaps = 0
        last_event_id = None
        for event in funding_events:
            assert len(event) >= 7
            previous_id, event_id = event[2], event[3]
            if not isinstance(previous_id, str) or not isinstance(event_id, str) or not event_id:
                raise AssertionError({"venue": venue, "malformed_funding_chain_event": event[:5]})
            if last_event_id is not None and previous_id != last_event_id:
                funding_chain_gaps += 1
                contiguous_suffix = []
            contiguous_suffix.append(event)
            last_event_id = event_id
        assert len(contiguous_suffix) >= 2, {
            "venue": venue, "funding_events": len(funding_events),
            "funding_chain_gaps": funding_chain_gaps,
            "contiguous_suffix": len(contiguous_suffix),
        }
        funding_chain_diagnostics[venue] = {
            "raw_funding_events": len(funding_events),
            "predecessor_discontinuities": funding_chain_gaps,
            "verified_contiguous_suffix_events": len(contiguous_suffix),
            "first_predecessor_id": contiguous_suffix[0][2],
            "last_event_id": contiguous_suffix[-1][3],
        }

        # Keep the latest publication for each settlement in the verified suffix.
        latest_by_settlement = {}
        for event in contiguous_suffix:
            data = event[6]
            assert isinstance(data, (list, tuple)) and len(data) >= 2
            try:
                rate = float(data[0])
                settlement = int(data[1])
            except (TypeError, ValueError, OverflowError) as exc:
                raise AssertionError({"venue": venue, "invalid_funding_payload": data}) from exc
            assert math.isfinite(rate), {"venue": venue, "rate": data[0]}
            assert settlement > 0, {"venue": venue, "settlement": data[1]}
            previous = latest_by_settlement.get(settlement)
            if previous is None or event[4] > previous[0][4]:
                latest_by_settlement[settlement] = (event, rate)
            elif event[4] == previous[0][4]:
                assert rate == previous[1], {
                    "venue": venue, "settlement": settlement,
                    "rates": [previous[1], rate],
                }
        assert latest_by_settlement, {"venue": venue, "event_count": len(events)}
        for event, rate in latest_by_settlement.values():
            timestamp_ms = event[4] // 1_000_000
            observations.append({
                "source_id": f"cryptostruct:{venue}",
                "venue_id": venue,
                "instrument_id": "BTCUSDT",
                "funding_time_ms": timestamp_ms,
                "available_at_ms": timestamp_ms,
                # Native CryptoStruct funding is a fraction; Lesson 36 contract is percent.
                "funding_rate_pct": rate * 100.0,
                "evidence_id": f"cryptostruct:{venue}:{event[3]}",
            })

    observed_at_ms = max(row["available_at_ms"] for row in observations)
    policy = {
        "instrument_id": "BTCUSDT",
        "candidate_side": "long",
        "available_at_ms": observed_at_ms,
        "max_age_ms": 100_000_000,
        "min_sources": 2,
        "min_venues": 2,
        "max_adverse_funding_pct": 0.0,
    }
    long_result = analyze_funding_pressure(
        observations, observed_at_ms=observed_at_ms, policy=policy,
    )
    policy["candidate_side"] = "short"
    short_result = analyze_funding_pressure(
        observations, observed_at_ms=observed_at_ms, policy=policy,
    )
    report = {
        "archives": archive_hashes,
        "funding_chain_diagnostics": funding_chain_diagnostics,
        "funding_observation_count": len(observations),
        "source_count": long_result.get("source_count"),
        "venue_count": long_result.get("venue_count"),
        "median_funding_rate_pct": long_result.get("median_funding_rate_pct"),
        "long_stance": long_result.get("stance"),
        "short_stance": short_result.get("stance"),
    }
    print("LESSON36_REAL_FUNDING_REPLAY", report, flush=True)

    assert long_result["status"] == "available", report
    assert short_result["status"] == "available", report
    assert long_result["source_count"] == 2
    assert long_result["venue_count"] == 2
    assert long_result["evidence_identity_mode"] == "explicit"
    assert long_result["derived_evidence_id_count"] == 0
    assert long_result["score"] is None
    assert short_result["score"] is None
    assert long_result["read_only"] is True
    assert long_result["real_orders_enabled"] is False
    assert long_result["historical_observation_only"] is True
