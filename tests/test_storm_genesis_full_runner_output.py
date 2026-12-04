from backend.learning.storm_genesis_consensus import run_full_genesis_evidence


def test_full_runner_exposes_every_lesson_with_runtime_explanation_and_no_quality_grade():
    result = run_full_genesis_evidence({
        "observed_at_ms": 1796380000000,
        "candidate_id": "BTCUSDT",
    })

    lessons = result["lesson_results"]
    explanations = result["lesson_explanations"]

    assert set(lessons) == {str(number) for number in range(1, 65)}
    assert len(explanations) == 64
    assert [item["lesson_id"] for item in explanations] == list(range(1, 65))
    assert all(isinstance(item.get("status"), str) for item in lessons.values())
    assert all(isinstance(item.get("explanation_fa"), str) and item["explanation_fa"]
               for item in explanations)
    assert result["lesson_coverage"]["total"] == 64

    # Engineering/curriculum grades are intentionally absent, not merely hidden.
    assert "curriculum_grading" not in result
    assert "lesson_quality_report" not in result
    assert "score_0_to_10" not in result

    # Market scoring remains fail-closed until separately validated OOS.
    assert result["genesis_score"] is None
    assert result["verdict"] == "UNKNOWN"
    assert result["mode"] == "SHADOW_ONLY"
    assert result["real_orders_enabled"] is False
    assert result["affects_radar_rank"] is False
