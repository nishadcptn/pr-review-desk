"""Upgrading installations that predate projects and per-user activity."""

from app import config, db


def test_init_backfills_legacy_repos_and_preserves_local_views(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "legacy.db")
    with db.tx() as conn:
        # Minimal subset of the old schema; absent tables are created by init().
        conn.executescript("""
            CREATE TABLE repos (
                id INTEGER PRIMARY KEY, full_name TEXT NOT NULL UNIQUE, added_at TEXT NOT NULL
            );
            CREATE TABLE pull_requests (
                id INTEGER PRIMARY KEY, repo_id INTEGER NOT NULL REFERENCES repos(id),
                number INTEGER NOT NULL, last_viewed_at TEXT
            );
            INSERT INTO repos VALUES (1, 'acme/one', '2025-01-01'), (2, 'acme/two', '2025-01-01');
            INSERT INTO pull_requests VALUES (1, 1, 4, '2025-01-02T00:00:00Z'), (2, 2, 5, NULL);
        """)

    db.init()

    projects = db.rows("SELECT id, name FROM projects")
    assert [p["name"] for p in projects] == ["Default"]
    default_id = projects[0]["id"]
    assert db.rows("SELECT full_name, project_id FROM repos ORDER BY id") == [
        {"full_name": "acme/one", "project_id": default_id},
        {"full_name": "acme/two", "project_id": default_id},
    ]
    assert db.rows("SELECT user_id, pr_id, last_viewed_at FROM pr_views") == [
        {"user_id": 0, "pr_id": 1, "last_viewed_at": "2025-01-02T00:00:00Z"},
    ]

    db.execute("UPDATE pr_views SET last_viewed_at = '2025-01-03T00:00:00Z' WHERE user_id = 0 AND pr_id = 1")
    db.init()

    assert db.rows("SELECT id, name FROM projects") == projects
    assert db.rows("SELECT user_id, pr_id, last_viewed_at FROM pr_views") == [
        {"user_id": 0, "pr_id": 1, "last_viewed_at": "2025-01-03T00:00:00Z"},
    ]


def test_fresh_install_has_a_project_to_add_repos_to(client):
    from tests.conftest import HEADERS

    projects = client.get("/api/me").json()["projects"]
    assert [p["name"] for p in projects] == ["Default"]
    # Adding a repository without choosing a project uses it.
    r = client.post("/api/repos", json={"repo": "not a repo"}, headers=HEADERS)
    assert r.status_code == 400 and "owner/repo" in r.json()["detail"]


def test_init_adds_finding_post_claims_to_an_existing_database():
    with db.tx() as conn:
        conn.execute("DROP TABLE finding_posts")

    db.init()
    db.init()

    columns = db.rows("PRAGMA table_info(finding_posts)")
    assert {c["name"] for c in columns} == {"finding_id", "marker", "body", "edited", "decided_by", "posted_as", "project_id"}
    foreign_key = next(row for row in db.rows("PRAGMA foreign_key_list(finding_posts)") if row["table"] == "findings")
    assert foreign_key["table"] == "findings"
    assert foreign_key["on_delete"] == "CASCADE"
