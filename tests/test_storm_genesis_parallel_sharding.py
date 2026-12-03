from collections import Counter

import pytest

from pytest_genesis_shard import shard_for_nodeid


def test_shard_assignment_is_deterministic_and_in_range():
    for index in range(500):
        nodeid = f"tests/test_lesson_{index % 64}.py::test_case_{index}"
        assigned = shard_for_nodeid(nodeid, 64)
        assert assigned == shard_for_nodeid(nodeid, 64)
        assert 0 <= assigned < 64


def test_64_workers_cover_synthetic_suite_exactly_once():
    nodeids = [f"tests/test_lesson_{i % 64}.py::test_case_{i}" for i in range(4096)]
    counts = Counter(shard_for_nodeid(nodeid, 64) for nodeid in nodeids)
    assert set(counts) == set(range(64))
    assert sum(counts.values()) == len(nodeids)


@pytest.mark.parametrize("count", [0, -1, 1.5, True])
def test_invalid_shard_count_is_rejected(count):
    with pytest.raises(ValueError):
        shard_for_nodeid("test::case", count)
