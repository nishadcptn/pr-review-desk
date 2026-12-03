from app import db
from app.service import Service, now
from tests.conftest import make_pr, make_project


def observation(title, line):
    return {"title": title, "body": "Review finding", "severity": "medium", "category": "bug",
            "path": "app.py", "line": line, "suggestion": None}


def record_review(pr_id, sha, findings):
    review = db.execute(
        "INSERT INTO reviews (pr_id, head_sha, status, started_at) VALUES (?, ?, 'running', ?)",
        (pr_id, sha, now()),
    )
    Service()._store_findings(pr_id, review, sha, findings, {"app.py": {4, 8, 9, 20}})
    db.execute("UPDATE reviews SET status = 'done' WHERE id = ?", (review,))
    return db.rows("SELECT * FROM findings WHERE review_id = ? ORDER BY id", (review,))


def test_incremental_review_links_shifted_findings_and_retains_history():
    pr = make_pr(make_project("Team"))["pr_id"]
    initial = record_review(pr, "head1", [observation("Persistent", 4), observation("Disappeared", 20)])
    latest = record_review(pr, "head2", [observation("Persistent", 8), observation("New", 9), observation("New", 9)])
    assert [(row["title"], row["lifecycle"]) for row in latest] == [("Persistent", "persistent"), ("New", "new")]
    assert latest[0]["previous_finding_id"] == initial[0]["id"]
    assert db.row("SELECT head_sha, lifecycle FROM findings WHERE id = ?", (initial[1]["id"],)) == {
        "head_sha": "head1", "lifecycle": "resolved",
    }


def test_incremental_review_keeps_decisions_and_distinct_same_title_locations():
    pr = make_pr(make_project("Team"))["pr_id"]
    initial = record_review(pr, "head1", [observation("Same title", 4), observation("Same title", 20)])
    db.execute("UPDATE findings SET status = 'posted' WHERE id = ?", (initial[0]["id"],))
    latest = record_review(pr, "head2", [observation("Same title", 8), observation("Same title", 20)])
    assert [(row["status"], row["previous_finding_id"]) for row in latest] == [
        ("outdated", initial[0]["id"]), ("pending", initial[1]["id"]),
    ]
    newest = record_review(pr, "head3", [observation("Same title", 8)])
    assert newest[0]["status"] == "outdated"
    assert db.row("SELECT status FROM findings WHERE id = ?", (initial[0]["id"],))["status"] == "posted"
