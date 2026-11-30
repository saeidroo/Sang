from __future__ import annotations

import json
import os
from pathlib import Path

import zstandard

from backend.learning.storm_genesis_context import (
    analyze_cryptostruct_derivatives_archive,
)


def _read_derivatives_events(path: Path):
    """Stream a full native day file and retain only derivative context events."""
    assert path.is_file()
    assert 100_000_000 <= path.stat().st_size <= 1_000_000_000
    expected_id = 2449
    event_types = {5, 9, 17, 18}
    prefixes = tuple(f"[{kind},{expected_id}," for kind in event_types)
    selected = []
    with zstandard.open(path, "rt", encoding="utf-8") as stream:
        first = stream.readline()
        assert first
        header = json.loads(first)
        instrument = header.get("instrument", {})
        assert instrument.get("id") == expected_id
        assert str(instrument.get("exchange_code", "")).lower() == "bybit"
        assert str(instrument.get("type", "")).lower() in ("perpetual", "future")
        for line_number, line in enumerate(stream, start=2):
            stripped = line.lstrip()
            if stripped.startswith(prefixes):
                message = json.loads(stripped)
                selected.append(message)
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


def test_real_bybit_btcusdt_archive_contains_funding_oi_and_liquidations():
    path = Path(os.environ["STORM_GENESIS_CRYPOSTRUCT_BYBIT_ARCHIVE"])
    header, events, observed_at_ns = _read_derivatives_events(path)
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
    print("REAL_BYBIT_DERIVATIVES_ARCHIVE", counts, flush=True)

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
    assert result["score"] is None
