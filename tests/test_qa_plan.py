from app import qa_plan, review_impact


def test_qa_plan_covers_five_test_types_and_uses_path_evidence():
    paths = ["app/auth.py", "app/migrations/003.sql", "README.md"]
    checks = qa_plan.generate(paths, review_impact.analyze(paths))
    assert {check["category"] for check in checks} == {
        "Functional", "Regression", "Negative", "Edge case", "Security",
    }
    for check in checks:
        assert check["scenario"] and check["expected"]
        assert set(check["paths"]) <= set(paths)
    assert any(check["paths"] == ["app/migrations/003.sql"] and "Upgrade" in check["scenario"] for check in checks)


def test_qa_plan_does_not_invent_evidence_for_empty_diff():
    assert qa_plan.generate([], review_impact.analyze([])) == []
