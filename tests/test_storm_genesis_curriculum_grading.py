"""Tests for the fail-closed Storm Genesis curriculum grading policy."""
from backend.learning.storm_genesis_curriculum_grading import (
    build_curriculum_grading,
    load_lesson_grade_registry,
)
from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

NOW = 1_800_000_000_000


def _valid_record(lesson_id, grade):
    rubric = {
        "scope": grade / 5,
        "implementation": grade / 5,
        "tests": grade / 5,
        "historical_verification": grade / 5,
        "downstream_safety": grade / 5,
    }
    return {
        "lesson_id": lesson_id,
        "grade_0_to_10": grade,
        "grade_status": "approved",
        "information_complete": True,
        "known_bug_count": 0,
        "open_blocker_count": 0,
        "verification_status": "passed",
        "reviewed_at": "2026-11-30",
        "rubric": rubric,
        "verification_runs": {
            "foundation": {"run_id": "1001", "status": "success", "tests_passed": 20},
            "genesis": {"run_id": "1002", "status": "success", "tests_passed": 30},
            "zip_audit": {"run_id": "1003", "status": "success"},
        },
        "evidence_refs": ["audit.md", "test_file.py"],
    }


def test_registered_lesson_3_grade_is_10_and_not_a_market_score():
    result = build_curriculum_grading()
    assert result["status"] == "available"
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert result["lesson_grades"]["3"]["grade_0_to_10"] == 10.0
    assert result["lesson_grades"]["4"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46
    assert result["policy"]["genesis_market_score_activated"] is False
    assert result["policy"]["real_orders_enabled"] is False


def test_incomplete_or_bugged_lessons_are_excluded_not_counted_as_zero():
    records = {
        "3": _valid_record(3, 10.0),
        "4": _valid_record(4, 9.0),
        "5": _valid_record(5, 8.0),
        "6": _valid_record(6, 7.0),
    }
    records["4"]["information_complete"] = False
    records["5"]["known_bug_count"] = 1
    records["6"]["open_blocker_count"] = 1

    result = build_curriculum_grading({"lessons": records}, expected_lessons=(3, 4, 5, 6))

    assert result["consensus_grade_0_to_10"] == 10.0
    assert result["eligible_lesson_ids"] == [3]
    assert result["ungraded_lesson_ids"] == [4, 5, 6]
    assert result["excluded_registered_lessons"] == {
        "4": "INFORMATION_INCOMPLETE",
        "5": "KNOWN_BUGS_PRESENT_OR_UNVERIFIED",
        "6": "OPEN_BLOCKERS_PRESENT_OR_UNVERIFIED",
    }


def test_consensus_grade_uses_only_other_eligible_lesson_grades():
    records = {
        "3": _valid_record(3, 10.0),
        "4": _valid_record(4, 8.0),
        "5": _valid_record(5, 6.0),
        "6": _valid_record(6, 9.0),
    }
    records["5"]["verification_status"] = "failed"
    result = build_curriculum_grading({"lessons": records}, expected_lessons=(3, 4, 5, 6))
    assert result["consensus_grade_0_to_10"] == 9.0
    assert result["eligible_lesson_ids"] == [3, 4, 6]
    assert result["ungraded_lesson_ids"] == [5]


def test_no_eligible_lesson_grade_is_not_fabricated():
    record = _valid_record(3, 10.0)
    record["known_bug_count"] = 2
    result = build_curriculum_grading(
        {"lessons": {"3": record}},
        expected_lessons=(3,),
    )
    assert result["status"] == "no_eligible_grades"
    assert result["consensus_grade_0_to_10"] is None
    assert result["ungraded_lesson_ids"] == [3]


def test_grade_range_rubric_and_ci_are_mandatory():
    records = {
        "3": _valid_record(3, 10.0),
        "4": _valid_record(4, 10.0),
        "5": _valid_record(5, 10.0),
        "6": _valid_record(6, 10.0),
    }
    records["3"]["grade_0_to_10"] = 11.0
    records["4"]["rubric"]["scope"] = 0.5
    records["5"]["verification_runs"]["genesis"]["status"] = "failure"
    records["6"]["verification_runs"]["zip_audit"]["run_id"] = ""
    result = build_curriculum_grading({"lessons": records}, expected_lessons=(3, 4, 5, 6))
    assert result["status"] == "no_eligible_grades"
    assert result["consensus_grade_0_to_10"] is None
    assert result["excluded_registered_lessons"] == {
        "3": "GRADE_OUT_OF_RANGE",
        "4": "GRADE_RUBRIC_TOTAL_MISMATCH",
        "5": "REQUIRED_CI_RUN_NOT_SUCCESSFUL",
        "6": "CI_RUN_ID_MISSING",
    }


def test_registry_loader_reads_recorded_lesson_grade():
    registry = load_lesson_grade_registry()
    assert registry["lessons"]["3"]["grade_0_to_10"] == 10.0
    assert registry["lessons"]["3"]["information_complete"] is True
    assert registry["lessons"]["5"]["grade_0_to_10"] == 9
    assert registry["lessons"]["5"]["grade_status"] == "approved"
    assert registry["lessons"]["6"]["grade_0_to_10"] == 10
    assert registry["lessons"]["6"]["grade_status"] == "approved"
    assert registry["lessons"]["9"]["grade_0_to_10"] == 9
    assert registry["lessons"]["9"]["grade_status"] == "approved"


def test_invalid_registry_and_expected_lesson_inputs_fail_closed():
    malformed = build_curriculum_grading({"lessons": []})
    assert malformed["status"] == "invalid_registry"
    assert malformed["consensus_grade_0_to_10"] is None

    bad_expected = build_curriculum_grading({"lessons": {}}, expected_lessons=(1, True))
    assert bad_expected["status"] == "invalid_request"
    assert bad_expected["consensus_grade_0_to_10"] is None


def test_full_genesis_runner_exposes_curriculum_grade_without_market_score():
    result = run_full_genesis_evidence({"observed_at_ms": NOW})
    grade = result["curriculum_grading"]
    assert grade["status"] == "available"
    assert grade["consensus_grade_0_to_10"] == 9.06
    assert grade["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert result["genesis_score"] is None
    assert result["verdict"] == "UNKNOWN"
    assert result["real_orders_enabled"] is False


def test_approved_lesson_4_grade_is_included_in_current_mean():
    registry = load_lesson_grade_registry()
    lesson4 = registry["lessons"]["4"]

    assert lesson4["grade_status"] == "approved"
    assert lesson4["grade_0_to_10"] == 9
    assert lesson4["information_complete"] is True
    assert lesson4["known_bug_count"] == 0
    assert lesson4["open_blocker_count"] == 0
    assert lesson4["verification_status"] == "passed"

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 4 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["4"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46



def test_approved_lesson_5_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson5 = registry["lessons"]["5"]

    assert lesson5["grade_status"] == "approved"
    assert lesson5["grade_0_to_10"] == 9
    assert lesson5["information_complete"] is True
    assert lesson5["known_bug_count"] == 0
    assert lesson5["open_blocker_count"] == 0
    assert lesson5["verification_status"] == "passed"

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 5 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["5"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46



def test_approved_lesson_7_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson7 = registry["lessons"]["7"]

    assert lesson7["grade_status"] == "approved"
    assert lesson7["grade_0_to_10"] == 9
    assert lesson7["information_complete"] is True
    assert lesson7["known_bug_count"] == 0
    assert lesson7["open_blocker_count"] == 0
    assert lesson7["verification_status"] == "passed"
    assert lesson7["verification_runs"]["foundation"]["status"] == "success"
    assert lesson7["verification_runs"]["genesis"]["status"] == "success"
    assert lesson7["verification_runs"]["zip_audit"]["status"] == "success"
    assert lesson7["verification_runs"]["foundation"]["run_id"]
    assert lesson7["verification_runs"]["genesis"]["run_id"]
    assert lesson7["verification_runs"]["zip_audit"]["run_id"]

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 7 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["7"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46


def test_approved_lesson_6_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson6 = registry["lessons"]["6"]

    assert lesson6["grade_status"] == "approved"
    assert lesson6["grade_0_to_10"] == 10
    assert lesson6["information_complete"] is True
    assert lesson6["known_bug_count"] == 0
    assert lesson6["open_blocker_count"] == 0
    assert lesson6["verification_status"] == "passed"

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 6 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["6"]["grade_0_to_10"] == 10.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46


def test_approved_lesson_8_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson8 = registry["lessons"]["8"]
    assert lesson8["grade_status"] == "approved"
    assert lesson8["grade_0_to_10"] == 9
    assert lesson8["information_complete"] is True
    assert lesson8["known_bug_count"] == 0
    assert lesson8["open_blocker_count"] == 0
    assert lesson8["verification_status"] == "passed"
    assert all(lesson8["verification_runs"][key]["status"] == "success" for key in ("foundation", "genesis", "zip_audit", "cryptostruct_native_l2"))
    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 8 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["8"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46



def test_approved_lesson_9_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson9 = registry["lessons"]["9"]
    assert lesson9["grade_status"] == "approved"
    assert lesson9["grade_0_to_10"] == 9
    assert lesson9["information_complete"] is True
    assert lesson9["known_bug_count"] == 0
    assert lesson9["open_blocker_count"] == 0
    assert lesson9["verification_status"] == "passed"
    assert all(
        lesson9["verification_runs"][key]["status"] == "success"
        for key in (
            "foundation", "genesis", "zip_audit",
            "cryptostruct_derivatives_native",
        )
    )
    assert lesson9["verification_runs"]["foundation"]["tests_passed"] == 351
    assert lesson9["verification_runs"]["genesis"]["tests_passed"] == 528

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 9 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["9"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46


def test_approved_lesson_10_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson10 = registry["lessons"]["10"]
    assert lesson10["grade_status"] == "approved"
    assert lesson10["grade_0_to_10"] == 9
    assert lesson10["information_complete"] is True
    assert lesson10["known_bug_count"] == 0
    assert lesson10["open_blocker_count"] == 0
    assert lesson10["verification_status"] == "passed"
    assert lesson10["verification_runs"]["foundation"]["status"] == "success"
    assert lesson10["verification_runs"]["genesis"]["status"] == "success"
    assert lesson10["verification_runs"]["zip_audit"]["status"] == "success"
    assert lesson10["verification_runs"]["real_binance_spot_breadth"]["status"] == "success"
    assert lesson10["verification_runs"]["real_binance_spot_breadth"]["tests_passed"] == 1

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 10 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["10"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46


def test_approved_lesson_11_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson11 = registry["lessons"]["11"]
    assert lesson11["grade_status"] == "approved"
    assert lesson11["grade_0_to_10"] == 9
    assert lesson11["information_complete"] is True
    assert lesson11["known_bug_count"] == 0
    assert lesson11["open_blocker_count"] == 0
    assert lesson11["verification_status"] == "passed"
    assert lesson11["verification_runs"]["foundation"]["status"] == "success"
    assert lesson11["verification_runs"]["genesis"]["status"] == "success"
    assert lesson11["verification_runs"]["zip_audit"]["status"] == "success"
    assert lesson11["verification_runs"]["real_binance_btc_eth_correlation"]["status"] == "success"
    assert lesson11["verification_runs"]["real_binance_btc_eth_correlation"]["tests_passed"] == 1

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 11 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["11"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46


def test_approved_lesson_12_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson12 = registry["lessons"]["12"]

    assert lesson12["grade_status"] == "approved"
    assert lesson12["grade_0_to_10"] == 9
    assert lesson12["information_complete"] is True
    assert lesson12["known_bug_count"] == 0
    assert lesson12["open_blocker_count"] == 0
    assert lesson12["verification_status"] == "passed"
    assert all(
        lesson12["verification_runs"][key]["status"] == "success"
        for key in ("foundation", "genesis", "zip_audit")
    )
    assert lesson12["verification_runs"]["foundation"]["tests_passed"] == 358
    assert lesson12["verification_runs"]["genesis"]["tests_passed"] == 553

    result = build_curriculum_grading()
    assert result["status"] == "available"
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 12 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["12"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46


def test_approved_lesson_13_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson13 = registry["lessons"]["13"]

    assert lesson13["grade_status"] == "approved"
    assert lesson13["grade_0_to_10"] == 9
    assert lesson13["information_complete"] is True
    assert lesson13["known_bug_count"] == 0
    assert lesson13["open_blocker_count"] == 0
    assert lesson13["verification_status"] == "passed"
    assert all(
        lesson13["verification_runs"][key]["status"] == "success"
        for key in ("foundation", "genesis", "zip_audit")
    )
    assert lesson13["verification_runs"]["foundation"]["tests_passed"] == 360
    assert lesson13["verification_runs"]["genesis"]["tests_passed"] == 566

    result = build_curriculum_grading()
    assert result["status"] == "available"
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 13 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["13"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46


def test_approved_lesson_14_grade_is_included_in_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson14 = registry["lessons"]["14"]

    assert lesson14["grade_status"] == "approved"
    assert lesson14["grade_0_to_10"] == 8
    assert lesson14["information_complete"] is True
    assert lesson14["known_bug_count"] == 0
    assert lesson14["open_blocker_count"] == 0
    assert lesson14["verification_status"] == "passed"
    assert all(
        lesson14["verification_runs"][key]["status"] == "success"
        for key in ("foundation", "genesis", "zip_audit", "real_historical_liquidation_oi_l2_replay")
    )
    assert lesson14["verification_runs"]["foundation"]["tests_passed"] == 170
    assert lesson14["verification_runs"]["genesis"]["tests_passed"] == 577
    assert lesson14["verification_runs"]["real_historical_liquidation_oi_l2_replay"]["tests_passed"] == 1

    result = build_curriculum_grading()
    assert result["status"] == "available"
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27]
    assert 14 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["14"]["grade_0_to_10"] == 8.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46



def test_approved_lesson_15_grade_is_included_after_all_required_ci_passed():
    registry = load_lesson_grade_registry()
    lesson15 = registry["lessons"]["15"]

    assert lesson15["grade_status"] == "approved"
    assert lesson15["grade_0_to_10"] == 9
    assert lesson15["information_complete"] is True
    assert lesson15["known_bug_count"] == 0
    assert lesson15["open_blocker_count"] == 0
    assert lesson15["verification_status"] == "passed"
    assert lesson15["verification_runs"]["foundation"]["status"] == "success"
    assert lesson15["verification_runs"]["genesis"]["status"] == "success"
    assert lesson15["verification_runs"]["zip_audit"]["status"] == "success"
    assert lesson15["verification_runs"]["historical_replay"]["status"] == "success"

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert 15 in result["eligible_lesson_ids"]
    assert 15 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["15"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46



def test_approved_lesson26_grade_is_included_after_historical_and_full_ci_passed():
    registry = load_lesson_grade_registry()
    lesson26 = registry["lessons"]["26"]

    assert lesson26["grade_status"] == "approved"
    assert lesson26["grade_0_to_10"] == 9
    assert lesson26["information_complete"] is True
    assert lesson26["known_bug_count"] == 0
    assert lesson26["open_blocker_count"] == 0
    assert lesson26["verification_status"] == "passed"
    assert all(
        lesson26["verification_runs"][key]["status"] == "success"
        for key in ("foundation", "genesis", "zip_audit", "historical_replay")
    )
    assert lesson26["verification_runs"]["foundation"]["tests_passed"] == 363
    assert lesson26["verification_runs"]["genesis"]["tests_passed"] == 691
    assert lesson26["verification_runs"]["genesis"]["tests_skipped"] == 24
    assert lesson26["verification_runs"]["historical_replay"]["tests_passed"] == 1

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27,
    ]
    assert 26 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["26"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46

def test_approved_lesson27_grade_is_included_after_full_historical_and_ci_verification():
    """The approved registry record is pinned to a successful full Genesis run."""
    registry = load_lesson_grade_registry()
    lesson27 = registry["lessons"]["27"]

    assert lesson27["grade_status"] == "approved"
    assert lesson27["grade_0_to_10"] == 9
    assert lesson27["information_complete"] is True
    assert lesson27["known_bug_count"] == 0
    assert lesson27["open_blocker_count"] == 0
    assert lesson27["verification_status"] == "passed"
    assert all(
        lesson27["verification_runs"][key]["status"] == "success"
        for key in ("foundation", "genesis", "zip_audit", "historical_replay")
    )
    assert lesson27["verification_runs"]["foundation"]["tests_passed"] == 364
    assert lesson27["verification_runs"]["genesis"]["tests_passed"] == 698
    assert lesson27["verification_runs"]["genesis"]["tests_skipped"] == 24
    assert lesson27["verification_runs"]["historical_replay"]["tests_passed"] == 1

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27,
    ]
    assert 27 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["27"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46



def test_approved_lesson25_grade_is_included_in_current_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson25 = registry["lessons"]["25"]

    assert lesson25["grade_status"] == "approved"
    assert lesson25["grade_0_to_10"] == 9
    assert lesson25["information_complete"] is True
    assert lesson25["known_bug_count"] == 0
    assert lesson25["open_blocker_count"] == 0
    assert lesson25["verification_status"] == "passed"
    assert all(
        lesson25["verification_runs"][key]["status"] == "success"
        for key in (
            "foundation", "genesis", "zip_audit",
            "lesson24_historical_replay", "lesson21_historical_replay",
            "lesson22_historical_replay",
        )
    )
    assert lesson25["verification_runs"]["foundation"]["tests_passed"] == 362
    assert lesson25["verification_runs"]["genesis"]["tests_passed"] == 682
    assert lesson25["verification_runs"]["genesis"]["tests_skipped"] == 24

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27,
    ]
    assert 25 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["25"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46


def test_approved_lesson24_grade_is_included_in_current_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson24 = registry["lessons"]["24"]

    assert lesson24["grade_status"] == "approved"
    assert lesson24["grade_0_to_10"] == 9
    assert lesson24["information_complete"] is True
    assert lesson24["known_bug_count"] == 0
    assert lesson24["open_blocker_count"] == 0
    assert lesson24["verification_status"] == "passed"
    assert all(
        lesson24["verification_runs"][key]["status"] == "success"
        for key in (
            "foundation", "genesis", "zip_audit",
            "historical_replay", "research_and_consensus_regressions",
        )
    )
    assert lesson24["verification_runs"]["foundation"]["tests_passed"] == 362
    assert lesson24["verification_runs"]["genesis"]["tests_passed"] == 669
    assert lesson24["verification_runs"]["historical_replay"]["tests_passed"] == 1
    assert lesson24["verification_runs"]["research_and_consensus_regressions"]["tests_passed"] == 88

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27,
    ]
    assert 24 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["24"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46


def test_approved_lesson23_grade_is_included_in_current_curriculum_mean():
    registry = load_lesson_grade_registry()
    lesson23 = registry["lessons"]["23"]

    assert lesson23["grade_status"] == "approved"
    assert lesson23["grade_0_to_10"] == 9
    assert lesson23["information_complete"] is True
    assert lesson23["known_bug_count"] == 0
    assert lesson23["open_blocker_count"] == 0
    assert lesson23["verification_status"] == "passed"
    assert all(
        lesson23["verification_runs"][key]["status"] == "success"
        for key in ("foundation", "genesis", "zip_audit")
    )
    assert lesson23["verification_runs"]["foundation"]["tests_passed"] == 362
    assert lesson23["verification_runs"]["genesis"]["tests_passed"] == 663

    result = build_curriculum_grading()
    assert result["consensus_grade_0_to_10"] == 9.06
    assert result["eligible_lesson_ids"] == [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23, 24, 25, 26, 27,
    ]
    assert 23 not in result["ungraded_lesson_ids"]
    assert 24 not in result["ungraded_lesson_ids"]
    assert result["lesson_grades"]["23"]["grade_0_to_10"] == 9.0
    assert result["coverage"]["graded_lesson_count"] == 18
    assert result["coverage"]["ungraded_lesson_count"] == 46
