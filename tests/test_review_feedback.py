from unittest.mock import Mock

from app import db, github
from tests.conftest import HEADERS, make_pr, make_project


def test_feedback_is_stored_once_and_remains_project_scoped(client, monkeypatch):
    project = make_project("Review")
    accepted = make_pr(project, number=1)
    dismissed = make_pr(project, number=2)
    monkeypatch.setattr(github, "post_inline_comment", Mock(return_value="https://github.com/acme/app/pull/1"))
    accept = f"/api/findings/{accepted['finding_id']}/accept"
    dismiss = f"/api/findings/{dismissed['finding_id']}/dismiss"
    for _ in range(2):
        assert client.post(accept, headers=HEADERS, json={}).status_code == 200
        assert client.post(dismiss, headers=HEADERS, json={"reason": "duplicate"}).status_code == 200
    assert db.rows("SELECT project_id, decision, reason FROM finding_feedback ORDER BY id") == [
        {"project_id": project, "decision": "accepted", "reason": None},
        {"project_id": project, "decision": "dismissed", "reason": "duplicate"},
    ]
    pr = f"/api/prs/{dismissed['pr_id']}"
    assert client.get(pr).json()["findings"][0]["feedback_decision"] == "dismissed"
    db.execute("UPDATE repos SET project_id = ? WHERE id = ?", (make_project("New scope"), dismissed["repo_id"]))
    assert client.get(pr).json()["findings"][0]["feedback_decision"] is None


def test_feedback_reason_is_validated_and_restore_records_history(client):
    f = make_pr(make_project("Review"))["finding_id"]
    path = f"/api/findings/{f}"
    assert client.post(f"{path}/decline", headers=HEADERS, json={"reason": "arbitrary"}).status_code == 422
    assert client.post(f"{path}/decline", headers=HEADERS, json={"reason": "incorrect"}).status_code == 200
    assert client.post(f"{path}/restore", headers=HEADERS).status_code == 200
    assert [r["decision"] for r in db.rows("SELECT decision FROM finding_feedback ORDER BY id")] == [
        "rejected", "restored",
    ]


def test_feedback_ordering_prefers_accepted_categories_within_same_severity(client, monkeypatch):
    project = make_project("Review")
    prior = make_pr(project, number=1)
    current = make_pr(project, number=2)
    db.execute("UPDATE findings SET category = 'performance' WHERE id = ?", (prior["finding_id"],))
    monkeypatch.setattr(github, "post_inline_comment", Mock(return_value="https://github.com/acme/app/pull/1"))
    assert client.post(f"/api/findings/{prior['finding_id']}/accept", headers=HEADERS, json={}).status_code == 200
    local = db.row("SELECT * FROM findings WHERE id = ?", (current["finding_id"],))
    db.execute(
        "INSERT INTO findings (pr_id, review_id, head_sha, severity, category, path, title, body, fingerprint, created_at) "
        "VALUES (?, ?, ?, ?, 'performance', 'z.py', 'Performance feedback', 'Example', 'perf', ?)",
        (local["pr_id"], local["review_id"], local["head_sha"], local["severity"], local["created_at"]),
    )
    findings = client.get(f"/api/prs/{current['pr_id']}").json()["findings"]
    assert findings[0]["title"] == "Performance feedback"
