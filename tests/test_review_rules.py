from app import github, review_rules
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


def test_versioned_rules_read_immutable_base_and_preserve_security(tmp_path):
    github.git("init", cwd=tmp_path)
    config = tmp_path / ".pr-review-desk.yml"
    config.write_text("profile: python\nminimum_severity: high\nignore: ['generated/*']\n")
    github.git("add", config.name, cwd=tmp_path)
    github.git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "base", cwd=tmp_path)
    base = github.git("rev-parse", "HEAD", cwd=tmp_path).strip()
    config.write_text("profile: java\nignore: ['*']\n")
    rules = review_rules.effective_repository(
        ReviewRules(minimum_severity="medium", instructions="Check transaction rollback."),
        review_rules.read_versioned(tmp_path, base),
    )
    assert "async blocking" in rules.instructions and "transaction rollback" in rules.instructions
    findings = [
        {"category": "bug", "severity": "medium", "path": "app/service.py"},
        {"category": "bug", "severity": "high", "path": "generated/types.py"},
        {"category": "security", "severity": "low", "path": "generated/types.py"},
    ]
    assert keep_findings(findings, ReviewRules(), rules) == [findings[0], findings[2]]


def test_versioned_rules_reject_yaml_aliases(monkeypatch, tmp_path):
    outputs = iter(["100644 blob object\t.pr-review-desk.yml", "50", "ignore: [&root '*', *root]"])
    monkeypatch.setattr(github, "git", lambda *args, **kwargs: next(outputs))
    assert review_rules.read_versioned(tmp_path, "base") == review_rules.VersionedRules()
