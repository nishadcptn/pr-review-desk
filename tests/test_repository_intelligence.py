from app import db, repository_intelligence
from tests.conftest import make_pr, make_project


def test_overlaps_are_current_open_and_repository_scoped(client):
    project = make_project("Team")
    target = make_pr(project, number=1)["pr_id"]
    overlap = make_pr(project, number=2)["pr_id"]
    stale = make_pr(project, number=3)["pr_id"]
    other = make_pr(project, "acme/other", 4)["pr_id"]
    for pr, paths in ((target, ["src/a.py", "src/b.py"]), (overlap, ["src/a.py", "src/c.py"]),
                      (stale, ["src/a.py"]), (other, ["src/a.py"])):
        review = db.row("SELECT id FROM reviews WHERE pr_id = ?", (pr,))
        with db.tx() as conn:
            repository_intelligence.index_paths(conn, review["id"], paths)
    db.execute("UPDATE pull_requests SET head_sha = 'new-head' WHERE id = ?", (stale,))
    data = client.get(f"/api/prs/{target}").json()["related_pull_requests"]
    assert [(row["id"], row["paths"], row["overlap_count"]) for row in data] == [(overlap, ["src/a.py"], 1)]
    assert repository_intelligence.overlaps(target, make_project("Other scope")) == []


def test_historical_candidates_use_final_review_and_observation_date(client):
    project = make_project("Team")
    relevant = make_pr(project, number=11)
    future = make_pr(project, number=12)
    stale = make_pr(project, number=13)
    elsewhere = make_pr(project, "acme/other", 14)
    for record, merged_at in ((relevant, "2026-11-15"), (future, "2026-12-01"),
                              (stale, "2026-11-10"), (elsewhere, "2026-11-10")):
        pr_id = record["pr_id"]
        review = db.row("SELECT id FROM reviews WHERE pr_id = ?", (pr_id,))
        with db.tx() as conn:
            repository_intelligence.index_paths(conn, review["id"], ["src/a.py", "src/b.py"])
            conn.execute("UPDATE pull_requests SET merged = 1, merged_at = ? WHERE id = ?", (merged_at, pr_id))
    db.execute("UPDATE pull_requests SET head_sha = 'different' WHERE id = ?", (stale["pr_id"],))
    response = client.get(
        f"/api/repos/{relevant['repo_id']}/historical-candidates",
        params=[("paths", "src/a.py"), ("paths", "src/b.py"), ("before", "2026-11-20")],
    )
    assert response.status_code == 200, response.text
    assert [(row["id"], row["paths"]) for row in response.json()] == [(relevant["pr_id"], ["src/a.py", "src/b.py"])]
    assert repository_intelligence.historical_candidates(
        relevant["repo_id"], make_project("Unrelated"), ["src/a.py"], None,
    ) == []
