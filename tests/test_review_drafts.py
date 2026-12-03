import json

from app import db
from tests.conftest import add_member, make_pr, make_project, make_user, sign_in


def test_description_uses_current_review_and_preserves_unrun_test_status(client):
    pr = make_pr(make_project("Team"))
    db.execute("UPDATE pull_requests SET head_sha = 'new' WHERE id = ?", (pr["pr_id"],))
    path = f"/api/prs/{pr['pr_id']}/description-draft"
    assert client.get(path).json()["markdown"] is None
    qa = [{"category": "Functional", "scenario": "Open dashboard", "steps": ["Sign in"], "expected": "Inbox opens"}]
    db.execute(
        "INSERT INTO reviews (pr_id, head_sha, status, started_at, summary, qa_plan) VALUES (?, 'new', 'done', '', ?, ?)",
        (pr["pr_id"], "Adds <new> behavior", json.dumps(qa)),
    )
    draft = client.get(path).json()["markdown"]
    assert "Adds \\<new\\> behavior" in draft
    assert "These tests have not been run." in draft
    assert "1. Sign in" in draft


def test_release_draft_uses_merged_prs_in_the_selected_project(client, auth_on):
    project = make_project("Team")
    merged = make_pr(project, "acme/visible", 21)
    hidden = make_pr(make_project("Private"), "acme/hidden", 22)
    db.execute("UPDATE pull_requests SET merged = 1, merged_at = '2026-12-02' WHERE id = ?", (merged["pr_id"],))
    viewer = make_user("reader@example.com")
    add_member(viewer, project, "viewer")
    sign_in(client, viewer)
    base = f"/api/repos/{merged['repo_id']}/release-notes"
    assert "#21" in client.get(base, params={"since": "2026-12-01"}).json()["markdown"]
    assert "No tracked" in client.get(base, params={"since": "2026-12-03"}).json()["markdown"]
    assert client.get(f"/api/repos/{hidden['repo_id']}/release-notes?since=2026-12-01").status_code in (403, 404)
