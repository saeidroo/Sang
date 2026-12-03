"""Regression tests for separating graded Genesis lessons from descriptive lessons."""
from backend.learning.storm_genesis_curriculum_grading import build_curriculum_grading
from backend.learning.storm_genesis_lesson_quality_report import build_lesson_quality_report


def test_registry_splits_14_approved_grades_from_50_descriptive_lessons():
    grading = build_curriculum_grading()
    report = build_lesson_quality_report(grading)

    assert report["status"] == "available"
    assert report["scored_lesson_count"] == 14
    assert report["descriptive_lesson_count"] == 50
    assert report["approved_quality_mean_0_to_10"] == 9.07
    assert [item["lesson_id"] for item in report["scored_lessons"]] == [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 27, 28,
    ]
    assert all(item["grade_type"] == "implementation_quality"
               for item in report["scored_lessons"])
    assert all(item["evidence_refs"] for item in report["scored_lessons"])
    assert all(item["quality_grade"] is None
               for item in report["descriptive_lessons"])
    assert report["market_score_activated"] is False
    assert report["real_orders_enabled"] is False


def test_descriptive_lessons_keep_real_runtime_explanation_and_reason():
    grading = {
        "consensus_grade_0_to_10": 8.0,
        "lesson_grades": {
            "3": {"grade_status": "approved", "grade_0_to_10": 8.0},
        },
    }
    runtime = {
        "4": {
            "result": {
                "lesson": 4,
                "status": "partial",
                "reason": "spread_not_supplied",
                "metrics": {"volume_ratio": 1.25},
                "score": 9.9,
            }
        }
    }

    report = build_lesson_quality_report(grading, runtime)
    lesson4 = next(item for item in report["descriptive_lessons"]
                   if item["lesson_id"] == 4)

    assert lesson4["runtime"]["status"] == "partial"
    assert lesson4["runtime"]["reason"] == "spread_not_supplied"
    assert lesson4["runtime"]["metrics"] == {"volume_ratio": 1.25}
    # An arbitrary runtime numeric field is never promoted to a curriculum grade.
    assert lesson4["quality_grade"] is None
    assert all(item["lesson_id"] != 4 for item in report["scored_lessons"])


def test_coordinators_are_descriptive_and_never_added_to_grade_average():
    grading = {
        "consensus_grade_0_to_10": 9.0,
        "lesson_grades": {
            "3": {"grade_status": "approved", "grade_0_to_10": 9.0},
            "20": {"grade_status": "approved", "grade_0_to_10": 10.0},
        },
    }

    report = build_lesson_quality_report(grading)
    lesson20 = next(item for item in report["descriptive_lessons"]
                    if item["lesson_id"] == 20)

    assert lesson20["role"] == "non_voting_coordinator"
    assert 20 not in [item["lesson_id"] for item in report["scored_lessons"]]
    assert report["approved_quality_mean_0_to_10"] == 9.0


def test_no_approved_grades_means_null_average_not_zero():
    report = build_lesson_quality_report({
        "consensus_grade_0_to_10": None,
        "lesson_grades": {},
    })

    assert report["scored_lesson_count"] == 0
    assert report["descriptive_lesson_count"] == 64
    assert report["approved_quality_mean_0_to_10"] is None
    assert all(item["quality_grade"] is None
               for item in report["descriptive_lessons"])


def test_unavailable_runtime_is_described_as_not_evaluated_without_fake_metrics():
    report = build_lesson_quality_report(
        {"consensus_grade_0_to_10": None, "lesson_grades": {}},
        {"52": {"status": "unavailable", "reason": "coverage_missing"}},
    )
    lesson52 = next(item for item in report["descriptive_lessons"]
                    if item["lesson_id"] == 52)

    assert lesson52["title"] == "تمرکز حجم معاملات نقدی"
    assert lesson52["runtime"]["status"] == "unavailable"
    assert lesson52["runtime"]["reason"] == "coverage_missing"
    assert "metrics" not in lesson52["runtime"]



def test_full_genesis_runner_exposes_the_report_for_all_64_lessons():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    result = run_full_genesis_evidence({"observed_at_ms": 1_800_000_000_000})
    report = result["lesson_quality_report"]

    assert report["scored_lesson_count"] == 14
    assert report["descriptive_lesson_count"] == 50
    assert report["approved_quality_mean_0_to_10"] == 9.07
    assert len(report["descriptive_lessons"]) == 50
    assert result["genesis_score"] is None
    assert result["verdict"] == "UNKNOWN"


def test_full_runner_preserves_lesson_evidence_metadata_in_descriptive_report():
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    result = run_full_genesis_evidence({
        "observed_at_ms": 1_800_000_000_000,
        "lesson_evidence_metadata": {
            "1": {
                "source_id": "fixture-provider-a",
                "observed_at_ms": 1_799_999_999_000,
                "available_at_ms": 1_799_999_999_100,
                "evidence_ids": ["fixture:lesson1:barset"],
                "event_ids": ["fixture:event:42"],
            }
        },
    })
    lesson1 = next(
        item for item in result["lesson_quality_report"]["descriptive_lessons"]
        if item["lesson_id"] == 1
    )

    assert lesson1["runtime"]["source_id"] == "fixture-provider-a"
    assert lesson1["runtime"]["observed_at_ms"] == 1_799_999_999_000
    assert lesson1["runtime"]["available_at_ms"] == 1_799_999_999_100
    assert lesson1["runtime"]["evidence_ids"] == ["fixture:lesson1:barset"]
    assert lesson1["runtime"]["event_ids"] == ["fixture:event:42"]



def test_descriptive_report_preserves_reason_codes_and_wrapper_provenance():
    grading = {"lesson_grades": {}}
    runtime = {
        "61": {
            "result": {
                "lesson": 61,
                "status": "partial",
                "reason_codes": ["FEED_STALE", "CACHE_FALLBACK_REJECTED"],
                "metrics": {"fresh_feed_count": 2},
            },
            "source_id": "news-provider-a",
            "observed_at_ms": 1_800_000_000_000,
            "available_at_ms": 1_800_000_000_010,
            "evidence_ids": ["news-health:feed-a"],
        }
    }

    report = build_lesson_quality_report(grading, runtime)
    lesson61 = next(item for item in report["descriptive_lessons"]
                    if item["lesson_id"] == 61)

    assert lesson61["runtime"]["status"] == "partial"
    assert lesson61["runtime"]["reason_codes"] == [
        "FEED_STALE", "CACHE_FALLBACK_REJECTED"
    ]
    assert lesson61["runtime"]["source_id"] == "news-provider-a"
    assert lesson61["runtime"]["observed_at_ms"] == 1_800_000_000_000
    assert lesson61["runtime"]["available_at_ms"] == 1_800_000_000_010
    assert lesson61["runtime"]["evidence_ids"] == ["news-health:feed-a"]


def test_every_descriptive_lesson_has_a_scope_explanation_and_explicit_role():
    report = build_lesson_quality_report({"lesson_grades": {}})
    assert len(report["descriptive_lessons"]) == 64
    for item in report["descriptive_lessons"]:
        assert item["scope_description"].strip()
        assert item["title"].strip()
        assert item["role"] in {"descriptive_evidence", "non_voting_coordinator"}
        assert item["quality_grade"] is None



def test_grade_registry_aliases_and_invalid_numeric_grades_cannot_inflate_mean():
    grading = {
        "lesson_grades": {
            "3": {"grade_status": "approved", "grade_0_to_10": 8.0},
            "03": {"grade_status": "approved", "grade_0_to_10": 10.0},
            "4": {"grade_status": "approved", "grade_0_to_10": float("nan")},
            "5": {"grade_status": "approved", "grade_0_to_10": float("inf")},
            "6": {"grade_status": "approved", "grade_0_to_10": True},
            "7": {"grade_status": "approved", "grade_0_to_10": 10.1},
            "8": {"grade_status": "pending", "grade_0_to_10": 9.0},
        }
    }

    report = build_lesson_quality_report(grading)

    assert report["scored_lesson_count"] == 1
    assert [item["lesson_id"] for item in report["scored_lessons"]] == [3]
    assert report["approved_quality_mean_0_to_10"] == 8.0

def test_wrapper_provenance_survives_null_or_empty_nested_fields():
    from backend.learning.storm_genesis_lesson_quality_report import _lesson_result

    wrapped = _lesson_result({
        "source_id": "provider-explicit",
        "source_ids": ["provider-explicit"],
        "observed_at_ms": 1_799_999_999_000,
        "available_at_ms": 1_799_999_999_100,
        "evidence_ids": ["evidence:outer"],
        "event_ids": ["event:outer"],
        "result": {
            "status": "partial",
            "reason_code": "INPUT_GAP",
            "source_id": None,
            "source_ids": [],
            "observed_at_ms": None,
            "available_at_ms": None,
            "evidence_ids": [],
            "event_ids": [],
        },
    })

    assert wrapped["status"] == "partial"
    assert wrapped["reason_code"] == "INPUT_GAP"
    assert wrapped["source_id"] == "provider-explicit"
    assert wrapped["source_ids"] == ["provider-explicit"]
    assert wrapped["observed_at_ms"] == 1_799_999_999_000
    assert wrapped["available_at_ms"] == 1_799_999_999_100
    assert wrapped["evidence_ids"] == ["evidence:outer"]
    assert wrapped["event_ids"] == ["event:outer"]

