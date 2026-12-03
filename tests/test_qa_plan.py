from app import qa_plan


def test_qa_plan_keeps_actionable_scenarios_with_verified_paths():
    check = {
        "category": "Functional",
        "scenario": "Move an appointment to a free time slot",
        "setup": "Create an appointment at 10:00 AM.",
        "steps": ["Change the appointment to 11:00 AM.", "Save and refresh the schedule."],
        "expected": "The appointment appears once at 11:00 AM and 10:00 AM is free.",
        "paths": ["app/schedule.py"],
    }
    raw = [
        None,
        {**check, "steps": ["", 1]},
        {**check, "paths": ["unchanged.py"]},
        {**check, "paths": ["app/schedule.py", None, "app/schedule.py", "unchanged.py"]},
        {**check, "scenario": check["scenario"].upper()},
    ]
    assert qa_plan.validate(raw, ["app/schedule.py"]) == [check]


def test_qa_plan_is_empty_without_a_valid_response_or_snapshot_evidence():
    assert qa_plan.validate(None, ["app/schedule.py"]) == []
    assert qa_plan.validate([{"category": "Functional"}], []) == []
