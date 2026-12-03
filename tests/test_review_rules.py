from app.review_rules import ReviewRules, keep_findings
from tests.conftest import HEADERS, make_pr, make_project, make_user, sign_in


def test_repository_rules_override_project_filters_and_keep_security():
    project = ReviewRules(minimum_severity="high", categories=["bug"])
    repo = ReviewRules(minimum_severity="medium", categories=["performance"])
    findings = [
        {"category": "bug", "severity": "high"},
        {"category": "performance", "severity": "medium"},
        {"category": "performance", "severity": "low"},
        {"category": "security", "severity": "low"},
    ]
    assert keep_findings(findings, project, repo) == [findings[1], findings[3]]
    assert keep_findings(findings, ReviewRules(), ReviewRules()) == findings


def test_review_rules_api_persists_scoped_preferences_and_validates_values(client):
    project = make_project("First")
    repository = make_pr(project)["repo_id"]
    other = make_project("Next")
    rules = {"instructions": "Prioritize API compatibility.", "categories": ["bug"], "minimum_severity": "high"}
    for path in (f"/api/projects/{project}", f"/api/repos/{repository}"):
        assert client.patch(path, headers=HEADERS, json={"review_rules": {"categories": ["unknown"]}}).status_code == 422
        response = client.patch(path, headers=HEADERS, json={"review_rules": rules})
        assert response.status_code == 200 and response.json()["review_rules"] == rules
    moved = client.patch(f"/api/repos/{repository}", headers=HEADERS, json={"project_id": other})
    assert moved.status_code == 200 and moved.json()["review_rules"] == ReviewRules().model_dump()


def test_review_rules_require_project_management(client, auth_on):
    project = make_project("Private")
    repository = make_pr(project)["repo_id"]
    sign_in(client, make_user("guest@example.com"))
    for path in (f"/api/projects/{project}", f"/api/repos/{repository}"):
        response = client.patch(path, headers=HEADERS, json={"review_rules": {"instructions": "Override"}})
        assert response.status_code in (403, 404)
