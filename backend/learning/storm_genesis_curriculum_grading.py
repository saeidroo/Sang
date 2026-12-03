"""Auditable lesson-quality grading for the Storm Genesis curriculum.

These grades measure implementation/audit completeness only. They are not
market-direction scores, trade recommendations, or profit probabilities.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Iterable


VERSION = "storm-genesis-curriculum-grading-v1"
REGISTRY_PATH = Path(__file__).with_name("storm_genesis_lesson_grade_registry.json")
REQUIRED_VERIFICATION_RUNS = ("foundation", "genesis", "zip_audit")
DEFAULT_EXPECTED_LESSONS = tuple(range(1, 65))


def load_lesson_grade_registry(path: str | Path | None = None) -> dict:
    """Load the reviewed grade registry stored beside this module."""
    registry_path = Path(path) if path is not None else REGISTRY_PATH
    try:
        with registry_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return {
            "registry_version": None,
            "lessons": {},
            "load_error": type(exc).__name__,
        }
    return data if isinstance(data, dict) else {
        "registry_version": None, "lessons": {}, "load_error": "registry_must_be_object"
    }


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_grade_record(record: Any, lesson_id: int) -> tuple[bool, str | None, float | None]:
    """Reject a grade unless information, defect and test gates all pass."""
    if not isinstance(record, dict):
        return False, "GRADE_RECORD_MUST_BE_OBJECT", None
    if record.get("lesson_id") != lesson_id or isinstance(record.get("lesson_id"), bool):
        return False, "LESSON_ID_MISMATCH", None
    if record.get("grade_status") != "approved":
        return False, "GRADE_NOT_APPROVED", None
    if record.get("information_complete") is not True:
        return False, "INFORMATION_INCOMPLETE", None
    if not _is_int(record.get("known_bug_count")) or record["known_bug_count"] != 0:
        return False, "KNOWN_BUGS_PRESENT_OR_UNVERIFIED", None
    if not _is_int(record.get("open_blocker_count")) or record["open_blocker_count"] != 0:
        return False, "OPEN_BLOCKERS_PRESENT_OR_UNVERIFIED", None
    if record.get("verification_status") != "passed":
        return False, "VERIFICATION_NOT_PASSED", None

    grade = record.get("grade_0_to_10")
    if isinstance(grade, bool) or not isinstance(grade, (int, float)):
        return False, "GRADE_MUST_BE_NUMERIC", None
    grade = float(grade)
    if not math.isfinite(grade) or not 0.0 <= grade <= 10.0:
        return False, "GRADE_OUT_OF_RANGE", None

    rubric = record.get("rubric")
    if not isinstance(rubric, dict) or not rubric:
        return False, "GRADE_RUBRIC_MISSING", None
    rubric_values = list(rubric.values())
    if any(
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(float(value)) or not 0.0 <= float(value) <= 2.0
        for value in rubric_values
    ):
        return False, "GRADE_RUBRIC_INVALID", None
    if not math.isclose(sum(float(value) for value in rubric_values), grade,
                        rel_tol=0.0, abs_tol=1e-9):
        return False, "GRADE_RUBRIC_TOTAL_MISMATCH", None

    runs = record.get("verification_runs")
    if not isinstance(runs, dict):
        return False, "VERIFICATION_RUNS_MISSING", None
    for run_name in REQUIRED_VERIFICATION_RUNS:
        run = runs.get(run_name)
        if not isinstance(run, dict) or run.get("status") != "success":
            return False, "REQUIRED_CI_RUN_NOT_SUCCESSFUL", None
        run_id = run.get("run_id")
        if not isinstance(run_id, (str, int)) or not str(run_id).strip():
            return False, "CI_RUN_ID_MISSING", None
        if run_name in ("foundation", "genesis"):
            passed = run.get("tests_passed")
            if not _is_int(passed) or passed <= 0:
                return False, "CI_TEST_COUNT_MISSING", None

    evidence = record.get("evidence_refs")
    if not isinstance(evidence, list) or not evidence or any(
        not isinstance(item, str) or not item.strip() for item in evidence
    ):
        return False, "AUDIT_EVIDENCE_REFERENCES_MISSING", None
    if not isinstance(record.get("reviewed_at"), str) or not record["reviewed_at"].strip():
        return False, "REVIEW_DATE_MISSING", None
    return True, None, grade


def build_curriculum_grading(
    registry: dict | None = None,
    *,
    expected_lessons: Iterable[int] = DEFAULT_EXPECTED_LESSONS,
) -> dict:
    """Average only approved, fully verified lesson grades; never penalize omissions.

    An incomplete or bugged lesson is excluded, not assigned zero. Grades from
    other eligible lessons remain in the current curriculum average.
    """
    data = load_lesson_grade_registry() if registry is None else registry
    expected = tuple(expected_lessons)
    if (not expected or any(not _is_int(item) or item <= 0 for item in expected)
            or len(set(expected)) != len(expected)):
        return {
            "version": VERSION, "status": "invalid_request",
            "consensus_grade_0_to_10": None,
            "reason": "expected_lessons_must_be_unique_positive_integers",
        }
    if not isinstance(data, dict) or not isinstance(data.get("lessons"), dict):
        return {
            "version": VERSION, "status": "invalid_registry",
            "consensus_grade_0_to_10": None,
            "reason": "grade_registry_must_contain_lessons_object",
        }

    records = data["lessons"]
    expected_set = set(expected)
    approved: dict[str, dict] = {}
    excluded: dict[str, str] = {}
    ungraded = []
    grade_values = []

    for lesson_id in expected:
        key = str(lesson_id)
        if key not in records:
            ungraded.append(lesson_id)
            continue
        valid, reason, grade = _validate_grade_record(records[key], lesson_id)
        if not valid:
            ungraded.append(lesson_id)
            excluded[key] = reason or "GRADE_NOT_ELIGIBLE"
            continue
        record = records[key]
        approved[key] = {
            "lesson_id": lesson_id,
            "grade_0_to_10": grade,
            "grade_status": "approved",
            "reviewed_at": record["reviewed_at"],
            "evidence_refs": list(record["evidence_refs"]),
        }
        grade_values.append(grade)

    if grade_values:
        consensus_grade = round(sum(grade_values) / len(grade_values), 2)
        status = "available"
    else:
        consensus_grade = None
        status = "no_eligible_grades"

    unexpected = sorted(
        key for key in records
        if str(key).isdigit() and int(key) not in expected_set
    )
    return {
        "version": VERSION,
        "status": status,
        "grade_semantics": (
            "quality_and_completion_of_verified_curriculum_lessons; "
            "not_market_direction_or_profit_probability"
        ),
        "scale": {"minimum": 0.0, "maximum": 10.0},
        "consensus_grade_0_to_10": consensus_grade,
        "aggregation_method": "equal_weight_mean_of_eligible_lesson_grades",
        "eligible_lesson_ids": [item["lesson_id"] for item in approved.values()],
        "lesson_grades": approved,
        "ungraded_lesson_ids": ungraded,
        "excluded_registered_lessons": excluded,
        "unexpected_registry_lesson_ids": unexpected,
        "coverage": {
            "expected_lesson_count": len(expected),
            "graded_lesson_count": len(approved),
            "ungraded_lesson_count": len(ungraded),
            "graded_ratio": round(len(approved) / len(expected), 4),
        },
        "policy": {
            "incomplete_lesson_gets_no_grade": True,
            "lesson_with_known_bugs_gets_no_grade": True,
            "lesson_with_open_blockers_gets_no_grade": True,
            "ungraded_lessons_are_excluded_not_zeroed": True,
            "other_eligible_lesson_grades_still_contribute": True,
            "coordination_lessons_can_be_graded_for_audit_quality_but_do_not_become_directional_votes": True,
            "genesis_market_score_activated": False,
            "trade_instruction_created": False,
            "real_orders_enabled": False,
        },
    }
