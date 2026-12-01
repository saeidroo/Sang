"""Deterministic Genesis curriculum grade aggregation.

Only fully approved, verified lessons contribute. Missing/in-progress grades are
excluded rather than coerced to zero. This is an audit-quality curriculum average,
not a market or trading score.
"""
from __future__ import annotations

import math
from typing import Any


def aggregate_lesson_grades(registry: Any) -> dict:
    if not isinstance(registry, dict):
        return {"status": "invalid_registry", "score_0_to_10": None,
                "eligible_lesson_ids": [], "excluded_lesson_ids": [],
                "registry_integrity_errors": ["registry_must_be_object"]}
    lessons = registry.get("lessons")
    if not isinstance(lessons, dict):
        return {"status": "invalid_registry", "score_0_to_10": None,
                "eligible_lesson_ids": [], "excluded_lesson_ids": [],
                "registry_integrity_errors": ["lessons_must_be_object"]}

    eligible: list[tuple[str, float]] = []
    excluded: list[str] = []
    errors: list[str] = []
    for lesson_id, lesson in lessons.items():
        if not isinstance(lesson, dict):
            excluded.append(str(lesson_id))
            errors.append(f"lesson_{lesson_id}_record_must_be_object")
            continue
        grade = lesson.get("grade_0_to_10")
        approved = lesson.get("grade_status") == "approved"
        requirements_ok = (
            lesson.get("information_complete") is True
            and lesson.get("known_bug_count") == 0
            and not isinstance(lesson.get("known_bug_count"), bool)
            and lesson.get("open_blocker_count") == 0
            and not isinstance(lesson.get("open_blocker_count"), bool)
            and lesson.get("verification_status") == "passed"
        )
        numeric_grade = (
            isinstance(grade, (int, float)) and not isinstance(grade, bool)
            and math.isfinite(float(grade)) and 0.0 <= float(grade) <= 10.0
        )
        if approved and requirements_ok and numeric_grade:
            eligible.append((str(lesson_id), float(grade)))
        else:
            excluded.append(str(lesson_id))
            if approved:
                errors.append(f"lesson_{lesson_id}_approved_record_fails_eligibility")

    if eligible:
        # A defective/ungraded lesson is excluded, not allowed to suppress
        # the mean of other independently approved lessons.
        status = "available_with_exclusions" if errors else "available"
        score = round(math.fsum(grade for _, grade in eligible) / len(eligible), 2)
    elif errors:
        status = "registry_integrity_error"
        score = None
    else:
        status = "no_graded_lessons"
        score = None

    return {
        "status": status,
        "score_0_to_10": score,
        "eligible_lesson_ids": [lesson_id for lesson_id, _ in eligible],
        "excluded_lesson_ids": excluded,
        "eligible_lesson_count": len(eligible),
        "excluded_lesson_count": len(excluded),
        "registry_integrity_errors": errors,
        "formula": "round(sum(eligible approved lesson grades) / eligible approved lesson count, 2)",
        "ungraded_lessons_are_zero": False,
    }
