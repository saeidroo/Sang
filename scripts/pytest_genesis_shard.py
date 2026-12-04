"""Deterministic pytest sharding for the 128 Storm Genesis audit workers."""
from __future__ import annotations

import hashlib
import os

# These tests require external archives downloaded by their dedicated workflows.
# Their unit/regression counterparts remain in the 64-worker suite.
DEDICATED_ARCHIVE_TESTS = (
    "::test_real_cryptostruct_ethusd_spot_day_replays_native_l2_and_trades",
    "::test_real_cryptostruct_hyperliquid_btc_perpetual_replays_native_l2_and_trades",
    "::test_real_bybit_btcusdt_archive_contains_funding_oi_and_liquidations",
    "::test_real_binance_usdtm_btcusdt_archive_contains_funding_oi_and_liquidations",
    "::test_lesson14_real_binance_historical_archive_replay_is_fail_closed",
)


def is_dedicated_archive_test(nodeid: str) -> bool:
    return any(fragment in nodeid for fragment in DEDICATED_ARCHIVE_TESTS)


def shard_for_nodeid(nodeid: str, shard_count: int = 64) -> int:
    if not isinstance(nodeid, str) or not nodeid:
        raise ValueError("nodeid must be a non-empty string")
    if isinstance(shard_count, bool) or not isinstance(shard_count, int) or shard_count < 1:
        raise ValueError("shard_count must be a positive integer")
    digest = hashlib.sha256(nodeid.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % shard_count


class GenesisShardPlugin:
    def __init__(self) -> None:
        self.index = int(os.environ.get("GENESIS_TEST_SHARD_INDEX", "0"))
        self.count = int(os.environ.get("GENESIS_TEST_SHARD_COUNT", "1"))
        if self.count < 1 or not 0 <= self.index < self.count:
            raise ValueError("invalid Genesis test shard index/count")

    def pytest_report_header(self, config):
        return f"Storm Genesis worker {self.index + 1}/{self.count}"

    def pytest_collection_modifyitems(self, config, items):
        selected = [
            item for item in items
            if not is_dedicated_archive_test(item.nodeid)
            and shard_for_nodeid(item.nodeid, self.count) == self.index
        ]
        deselected = [item for item in items if item not in selected]
        items[:] = selected
        if deselected:
            config.hook.pytest_deselected(items=deselected)


def pytest_configure(config):
    config.pluginmanager.register(GenesisShardPlugin(), "storm-genesis-shard")
