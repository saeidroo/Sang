import pytest

from backend.learning.storm_genesis_grading import aggregate_lesson_grades


def lesson(grade, status="approved", complete=True, bugs=0, blockers=0, verification="passed"):
    return {
        "grade_0_to_10": grade,
        "grade_status": status,
        "information_complete": complete,
        "known_bug_count": bugs,
        "open_blocker_count": blockers,
        "verification_status": verification,
    }


def test_ungraded_and_in_progress_lessons_are_excluded_not_zero():
    out = aggregate_lesson_grades({
        "lessons": {
            "3": lesson(10),
            "4": lesson(None, status="in_progress", complete=False,
                        bugs=None, blockers=None, verification="in_progress"),
        }
    })
    assert out["status"] == "available"
    assert out["score_0_to_10"] == 10
    assert out["eligible_lesson_ids"] == ["3"]
    assert out["excluded_lesson_ids"] == ["4"]
    assert out["ungraded_lessons_are_zero"] is False


def test_approved_lessons_use_equal_weight_arithmetic_mean():
    out = aggregate_lesson_grades({"lessons": {"1": lesson(8), "2": lesson(10)}})
    assert out["score_0_to_10"] == 9
    assert out["eligible_lesson_count"] == 2


def test_three_approved_lesson_grades_are_rounded_to_two_decimals():
    out = aggregate_lesson_grades({
        "lessons": {"3": lesson(10), "4": lesson(9), "5": lesson(9)}
    })
    assert out["eligible_lesson_ids"] == ["3", "4", "5"]
    assert out["score_0_to_10"] == 9.33


def test_no_approved_lessons_returns_null_not_zero():
    out = aggregate_lesson_grades({"lessons": {"4": lesson(None, status="in_progress")}})
    assert out["status"] == "no_graded_lessons"
    assert out["score_0_to_10"] is None


def test_inconsistent_approved_lesson_is_excluded_and_fails_closed():
    out = aggregate_lesson_grades({
        "lessons": {"3": lesson(10), "4": lesson(9, bugs=1)}
    })
    assert out["status"] == "available_with_exclusions"
    assert out["score_0_to_10"] == 10
    assert out["eligible_lesson_ids"] == ["3"]
    assert out["registry_integrity_errors"] == [
        "lesson_4_approved_record_fails_eligibility"
    ]


@pytest.mark.parametrize("grade", [True, float("nan"), float("inf"), -1, 10.1, None])
def test_invalid_grade_never_enters_aggregate(grade):
    out = aggregate_lesson_grades({"lessons": {"1": lesson(grade)}})
    assert out["status"] == "registry_integrity_error"
    assert out["score_0_to_10"] is None



def test_committed_lesson_registry_and_stored_aggregate_match_grade_policy():
    import json
    from pathlib import Path

    registry_path = (
        Path(__file__).resolve().parents[1]
        / "backend" / "learning" / "storm_genesis_lesson_grade_registry.json"
    )
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    result = aggregate_lesson_grades(registry)

    assert result["status"] == "available"
    assert result["eligible_lesson_ids"] == ["3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "23", "24", "25", "26", "27"]
    assert result["score_0_to_10"] == 9.06
    assert registry["current_aggregate"]["score_0_to_10"] == result["score_0_to_10"]
    assert registry["current_aggregate"]["eligible_lessons"] == result["eligible_lesson_ids"]
    assert registry["lessons"]["7"]["grade_0_to_10"] == 9
    assert registry["lessons"]["7"]["grade_status"] == "approved"
    assert registry["lessons"]["5"]["grade_0_to_10"] == 9
    assert registry["lessons"]["5"]["grade_status"] == "approved"
    assert registry["lessons"]["6"]["grade_0_to_10"] == 10
    assert registry["lessons"]["6"]["grade_status"] == "approved"
    assert registry["lessons"]["4"]["grade_0_to_10"] == 9
    assert registry["lessons"]["4"]["grade_status"] == "approved"
    assert registry["lessons"]["8"]["grade_0_to_10"] == 9
    assert registry["lessons"]["8"]["grade_status"] == "approved"
    assert registry["lessons"]["9"]["grade_0_to_10"] == 9
    assert registry["lessons"]["9"]["grade_status"] == "approved"
    assert registry["lessons"]["10"]["grade_0_to_10"] == 9
    assert registry["lessons"]["10"]["grade_status"] == "approved"
    assert registry["lessons"]["24"]["grade_0_to_10"] == 9
    assert registry["lessons"]["24"]["grade_status"] == "approved"
    assert registry["lessons"]["25"]["grade_0_to_10"] == 9
    assert registry["lessons"]["25"]["grade_status"] == "approved"
    assert registry["lessons"]["26"]["grade_0_to_10"] == 9
    assert registry["lessons"]["26"]["grade_status"] == "approved"
    assert registry["lessons"]["27"]["grade_0_to_10"] == 9
    assert registry["lessons"]["27"]["grade_status"] == "approved"
    assert registry["lessons"]["11"]["grade_0_to_10"] == 9
    assert registry["lessons"]["11"]["grade_status"] == "approved"
    assert registry["lessons"]["12"]["grade_0_to_10"] == 9
    assert registry["lessons"]["12"]["grade_status"] == "approved"
    assert registry["lessons"]["13"]["grade_0_to_10"] == 9
    assert registry["lessons"]["13"]["grade_status"] == "approved"
    assert registry["lessons"]["15"]["grade_0_to_10"] == 9
    assert registry["lessons"]["15"]["grade_status"] == "approved"


def test_invalid_lesson_grade_is_excluded_while_other_approved_grades_are_averaged():
    out = aggregate_lesson_grades({
        "lessons": {
            "3": lesson(10),
            "4": lesson(float("nan")),
            "5": lesson(8),
        }
    })
    assert out["status"] == "available_with_exclusions"
    assert out["score_0_to_10"] == 9
    assert out["eligible_lesson_ids"] == ["3", "5"]
    assert out["excluded_lesson_ids"] == ["4"]
    assert out["registry_integrity_errors"] == [
        "lesson_4_approved_record_fails_eligibility"
    ]
