from collections import Counter

import pytest

from pytest_genesis_shard import is_dedicated_archive_test, shard_for_nodeid


def test_shard_assignment_is_deterministic_and_in_range():
    for index in range(1000):
        nodeid = f"tests/test_lesson_{index % 64}.py::test_case_{index}"
        assigned = shard_for_nodeid(nodeid, 128)
        assert assigned == shard_for_nodeid(nodeid, 128)
        assert 0 <= assigned < 128


def test_128_workers_cover_synthetic_suite_exactly_once():
    nodeids = [f"tests/test_lesson_{i % 64}.py::test_case_{i}" for i in range(8192)]
    counts = Counter(shard_for_nodeid(nodeid, 128) for nodeid in nodeids)
    assert set(counts) == set(range(128))
    assert sum(counts.values()) == len(nodeids)


@pytest.mark.parametrize("count", [0, -1, 1.5, True])
def test_invalid_shard_count_is_rejected(count):
    with pytest.raises(ValueError):
        shard_for_nodeid("test::case", count)


@pytest.mark.parametrize("nodeid", [
    "tests/test_storm_genesis_lesson8_cryptostruct_archive.py::test_real_cryptostruct_ethusd_spot_day_replays_native_l2_and_trades",
    "tests/test_storm_genesis_lesson8_cryptostruct_archive.py::test_real_cryptostruct_hyperliquid_btc_perpetual_replays_native_l2_and_trades",
    "tests/test_storm_genesis_lesson9_cryptostruct_archive.py::test_real_bybit_btcusdt_archive_contains_funding_oi_and_liquidations",
    "tests/test_storm_genesis_lesson9_cryptostruct_archive.py::test_real_binance_usdtm_btcusdt_archive_contains_funding_oi_and_liquidations",
    "tests/test_storm_genesis_lesson14_historical_archive.py::test_lesson14_real_binance_historical_archive_replay_is_fail_closed",
])
def test_external_archive_replays_stay_in_dedicated_workflows(nodeid):
    assert is_dedicated_archive_test(nodeid)


def test_lesson_unit_and_regression_tests_are_not_excluded():
    assert not is_dedicated_archive_test("tests/test_storm_genesis_lessons_56_64.py::test_news_bridge")
    assert not is_dedicated_archive_test("tests/test_storm_genesis_lesson8_unit.py::test_parser")
