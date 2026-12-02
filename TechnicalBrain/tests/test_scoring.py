from technical_brain.contracts import EngineResult, EngineStatus, Direction
from technical_brain.scoring import aggregate_results


def test_abstention_is_not_counted_as_zero():
    results = [
        EngineResult("trend", "0.1", EngineStatus.VALID, 8.0, 3.0, weight=1.0),
        EngineResult("ichimoku", "0.1", EngineStatus.ABSTAIN, weight=1.0, abstain_reason="warmup"),
    ]
    result = aggregate_results("SOLUSDT", "1h", 10000, results, min_coverage=0.4)
    assert result.direction == Direction.LONG
    assert result.long_score == 8.0
    assert result.coverage == 0.5


def test_low_coverage_returns_unavailable_not_zero():
    results = [
        EngineResult("trend", "0.1", EngineStatus.VALID, 8.0, 3.0, weight=1.0),
        EngineResult("structure", "0.1", EngineStatus.ABSTAIN, weight=4.0),
    ]
    result = aggregate_results("SOLUSDT", "1h", 10000, results, min_coverage=0.6)
    assert result.direction == Direction.UNAVAILABLE
    assert result.score is None


def test_short_direction_is_symmetric():
    result = aggregate_results(
        "ICPUSDT", "1d", 10000,
        [EngineResult("test", "0.1", EngineStatus.VALID, 2.0, 8.0)],
    )
    assert result.direction == Direction.SHORT
    assert result.score == 8.0


def test_correlated_structure_engines_are_capped_as_one_group():
    results = [
        EngineResult("market_structure", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("bos_choch", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("trend", "0.1", EngineStatus.VALID, 0.0, 10.0),
        EngineResult("liquidity_sweep", "0.1", EngineStatus.VALID, 0.0, 10.0),
    ]
    result = aggregate_results("SOLUSDT", "1h", 10000, results)
    assert result.direction == Direction.SHORT
    assert result.long_score < result.short_score
    assert result.coverage == 1.0


def test_one_valid_engine_in_a_correlated_group_does_not_hide_abstentions():
    results = [
        EngineResult("market_structure", "0.1", EngineStatus.VALID, 8.0, 2.0),
        EngineResult("bos_choch", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_break"),
        EngineResult("trend", "0.1", EngineStatus.VALID, 7.0, 3.0),
    ]
    result = aggregate_results("SOLUSDT", "1h", 10000, results)
    assert result.coverage == 0.6667
    assert result.direction == Direction.LONG


def test_boolean_or_non_numeric_weight_is_rejected_without_crashing():
    results = [
        EngineResult("bad_weight", "0.1", EngineStatus.VALID, 8.0, 2.0, weight=True),
        EngineResult("good", "0.1", EngineStatus.VALID, 7.0, 3.0),
    ]
    result = aggregate_results("SOLUSDT", "1h", 10000, results)
    assert result.direction == Direction.LONG
    assert result.errors["bad_weight"] == "INVALID_SCORE_OR_WEIGHT"

def test_maximum_liquidity_score_cannot_override_four_opposing_engine_groups():
    results = [
        EngineResult("liquidity_sweep", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("trend", "0.1", EngineStatus.VALID, 0.0, 10.0),
        EngineResult("momentum", "0.1", EngineStatus.VALID, 0.0, 10.0),
        EngineResult("fvg", "0.1", EngineStatus.VALID, 0.0, 10.0),
        EngineResult("volatility", "0.1", EngineStatus.VALID, 0.0, 10.0),
    ]

    result = aggregate_results("SOLUSDT", "1h", 10000, results)

    assert result.direction == Direction.SHORT
    assert result.long_score == 2.0
    assert result.short_score == 8.0
    assert result.score == 8.0
    assert result.coverage == 1.0

def test_single_valid_liquidity_group_cannot_issue_direction_when_all_other_groups_abstain():
    results = [
        EngineResult("liquidity_sweep", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("trend", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_trend"),
        EngineResult("momentum", "0.1", EngineStatus.ABSTAIN, abstain_reason="warmup"),
        EngineResult("fvg", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_gap"),
        EngineResult("volatility", "0.1", EngineStatus.ABSTAIN, abstain_reason="insufficient_history"),
    ]

    result = aggregate_results("SOLUSDT", "1h", 10000, results)

    assert result.direction == Direction.UNAVAILABLE
    assert result.score is None
    assert result.long_score is None
    assert result.short_score is None
    assert result.coverage == 0.2

def test_two_of_five_groups_at_exact_coverage_boundary_can_issue_direction():
    results = [
        EngineResult("trend", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("momentum", "0.1", EngineStatus.VALID, 8.0, 2.0),
        EngineResult("fvg", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_zone"),
        EngineResult("liquidity_sweep", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_sweep"),
        EngineResult("volatility", "0.1", EngineStatus.ABSTAIN, abstain_reason="insufficient_history"),
    ]

    result = aggregate_results("SOLUSDT", "1h", 10000, results)

    assert result.coverage == 0.4
    assert result.direction == Direction.LONG
    assert result.long_score == 9.0
    assert result.short_score == 1.0


def test_two_of_five_groups_with_equal_opposing_votes_return_neutral():
    results = [
        EngineResult("trend", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("momentum", "0.1", EngineStatus.VALID, 0.0, 10.0),
        EngineResult("fvg", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_zone"),
        EngineResult("liquidity_sweep", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_sweep"),
        EngineResult("volatility", "0.1", EngineStatus.ABSTAIN, abstain_reason="insufficient_history"),
    ]

    result = aggregate_results("SOLUSDT", "1h", 10000, results)

    assert result.coverage == 0.4
    assert result.direction == Direction.NEUTRAL
    assert result.score == 5.0

def test_four_correlated_structure_engines_do_not_inflate_coverage_as_four_groups():
    results = [
        EngineResult("market_structure", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("bos_choch", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("trend", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("ichimoku", "0.1", EngineStatus.VALID, 10.0, 0.0),
        EngineResult("momentum", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_momentum"),
        EngineResult("fvg", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_zone"),
        EngineResult("liquidity_sweep", "0.1", EngineStatus.ABSTAIN, abstain_reason="no_sweep"),
        EngineResult("volatility", "0.1", EngineStatus.ABSTAIN, abstain_reason="insufficient_history"),
    ]

    result = aggregate_results("SOLUSDT", "1h", 10000, results)

    assert result.coverage == 0.2
    assert result.direction == Direction.UNAVAILABLE
    assert result.score is None


def test_long_short_results_include_directional_confirmation_badges():
    long_result = aggregate_results(
        "SOLUSDT", "1h", 10000,
        [EngineResult("trend", "0.1", EngineStatus.VALID, 9.0, 2.0)],
    )
    short_result = aggregate_results(
        "SOLUSDT", "1h", 10000,
        [EngineResult("trend", "0.1", EngineStatus.VALID, 2.0, 9.0)],
    )

    long_badge = long_result.to_dict()["signal_confirmation"]
    short_badge = short_result.to_dict()["signal_confirmation"]

    assert long_badge == {
        "confirmed": True,
        "direction": "LONG",
        "mark": "✓",
        "color": "green",
        "label": "تأیید لانگ",
    }
    assert short_badge == {
        "confirmed": True,
        "direction": "SHORT",
        "mark": "✓",
        "color": "red",
        "label": "تأیید شورت",
    }


def test_neutral_and_unavailable_results_do_not_show_confirmation_tick():
    neutral = aggregate_results(
        "SOLUSDT", "1h", 10000,
        [EngineResult("trend", "0.1", EngineStatus.VALID, 5.0, 5.0)],
    )
    unavailable = aggregate_results("SOLUSDT", "1h", 10000, [])

    for result in (neutral, unavailable):
        badge = result.to_dict()["signal_confirmation"]
        assert badge["confirmed"] is False
        assert badge["mark"] is None
        assert badge["color"] == "neutral"

def test_engine_error_reduces_coverage_without_becoming_a_zero_vote():
    results = [
        EngineResult("trend", "0.1", EngineStatus.VALID, 8.0, 2.0, weight=1.0),
        EngineResult("momentum", "0.1", EngineStatus.ERROR, weight=1.0),
    ]
    result = aggregate_results("SOLUSDT", "1h", 10000, results)

    assert result.direction == Direction.LONG
    assert result.long_score == 8.0
    assert result.short_score == 2.0
    assert result.coverage == 0.5
    assert result.errors == {"momentum": "ENGINE_ERROR"}
    assert result.valid_engines == ("trend",)


def test_non_finite_engine_score_is_rejected_without_fake_direction():
    results = [
        EngineResult("broken", "0.1", EngineStatus.VALID, float("nan"), 1.0),
    ]
    result = aggregate_results("SOLUSDT", "1h", 10000, results)

    assert result.direction == Direction.UNAVAILABLE
    assert result.score is None
    assert result.long_score is None
    assert result.short_score is None
    assert result.errors == {"broken": "INVALID_SCORE_OR_WEIGHT"}
    assert result.valid_engines == ()
