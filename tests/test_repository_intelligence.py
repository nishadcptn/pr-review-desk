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
