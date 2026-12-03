import json

from app import db
from tests.conftest import add_member, make_pr, make_project, make_user, sign_in


def test_inbox_can_reach_rows_beyond_the_legacy_limit(client):
    project = make_project("Team")
    repo = make_pr(project)["repo_id"]
    db.execute("UPDATE pull_requests SET updated_at = '2025-01-01' WHERE repo_id = ?", (repo,))
    with db.tx() as conn:
        conn.executemany(
            "INSERT INTO pull_requests (repo_id, number, title, head_sha, updated_at) "
            "VALUES (?, ?, ?, 'abc123', '2025-01-01')",
            [(repo, n, f"Pull request {n}") for n in range(2, 511)],
        )

    legacy = client.get("/api/prs").json()
    assert isinstance(legacy, list) and len(legacy) == 500
    paged = client.get("/api/prs?page=51&page_size=10&sort=oldest").json()
    assert len(paged["items"]) == 10 and not paged["has_next"]
    assert [pr["number"] for pr in paged["items"]] == list(range(501, 511))


def test_inbox_filters_and_author_facets_are_scoped(client, auth_on):
    team = make_project("Team")
    allowed = make_pr(team, "acme/allowed", 5)["pr_id"]
    excluded = make_pr(make_project("Private"), "acme/private", 9)["pr_id"]
    db.execute("UPDATE pull_requests SET title = 'Cut 100% runtime', author = 'alice' WHERE id = ?", (allowed,))
    db.execute("UPDATE pull_requests SET title = 'Cut runtime', author = 'bob' WHERE id = ?", (excluded,))
    user = make_user("reader@example.com")
    add_member(user, team, "viewer")
    sign_in(client, user)

    response = client.get("/api/prs", params={
        "page": 1, "q": "100%", "filter": "pending", "review_status": "done", "author": "ALICE",
    })
    assert response.status_code == 200
    results = response.json()
    assert [pr["id"] for pr in results["items"]] == [allowed]
    assert results["authors"] == [{"author": "alice", "count": 1}]
    assert client.get("/api/prs?page=1&q=acme/private").json()["items"] == []
    assert client.get("/api/prs?page=0").status_code == 422


def test_inbox_only_shows_risk_for_the_current_reviewed_commit(client):
    pr_id = make_pr(make_project("Team"))["pr_id"]
    risk = {"level": "elevated", "reasons": ["Security review findings: 1."]}
    db.execute("UPDATE pull_requests SET head_sha = 'reviewed' WHERE id = ?", (pr_id,))
    db.execute(
        "INSERT INTO reviews (pr_id, head_sha, status, started_at, impact) VALUES (?, ?, 'done', ?, ?)",
        (pr_id, "reviewed", "2026-12-03", json.dumps({"merge_risk": risk})),
    )
    assert client.get("/api/prs?page=1").json()["items"][0]["merge_risk"] == risk
    db.execute("UPDATE pull_requests SET head_sha = 'new' WHERE id = ?", (pr_id,))
    assert client.get("/api/prs?page=1").json()["items"][0]["merge_risk"] is None


def test_inbox_priorities_sort_before_pagination(client):
    project = make_project("Team")
    first = make_pr(project, "acme/first")["pr_id"]
    second = make_pr(project, "acme/second")["pr_id"]
    db.execute("UPDATE pull_requests SET head_sha = 'one', review_decision = 'APPROVED' WHERE id = ?", (first,))
    db.execute("UPDATE pull_requests SET review_decision = 'CHANGES_REQUESTED' WHERE id = ?", (second,))
    db.execute(
        "INSERT INTO reviews (pr_id, head_sha, status, started_at, impact) VALUES (?, 'one', 'done', '', ?)",
        (first, json.dumps({"merge_risk": {"level": "elevated", "reasons": []}})),
    )
    for sorting, expected in (("risk", first), ("urgency", second)):
        response = client.get("/api/prs", params={"page": 1, "page_size": 1, "sort": sorting})
        assert response.status_code == 200, response.text
        assert [pr["id"] for pr in response.json()["items"]] == [expected]
