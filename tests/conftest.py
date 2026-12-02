"""Test fixtures: a fresh database per test, and helpers to sign in and create data.

Nothing here talks to GitHub or Claude: tests replace those calls with fakes.
"""

import pytest
from fastapi.testclient import TestClient

from app import auth, config, db
from app.main import app
from app.service import now

HEADERS = {"X-PR-Reviewer": "1"}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    monkeypatch.setattr(config, "SECRET_KEY", "x" * 40)
    monkeypatch.setattr(config, "ADMIN_EMAILS", ["admin@example.com"])
    monkeypatch.setattr(config, "ALLOWED_EMAIL_DOMAINS", [])
    db.init()


@pytest.fixture
def auth_on(monkeypatch):
    monkeypatch.setattr(config, "AUTH_ENABLED", True)


@pytest.fixture
def client():
    # Not used as a context manager, so the background service doesn't start.
    return TestClient(app, base_url="http://127.0.0.1")


def make_user(email: str, *, admin: bool = False) -> int:
    return db.execute(
        "INSERT INTO users (email, name, is_admin, created_at) VALUES (?, ?, ?, ?)",
        (email, email.split("@")[0], int(admin), now()),
    )


def sign_in(client: TestClient, user_id: int) -> TestClient:
    client.cookies.set(auth.SESSION_COOKIE, auth.create_session(user_id))
    return client


def make_project(name: str, **fields) -> int:
    project_id = db.execute("INSERT INTO projects (name, created_at) VALUES (?, ?)", (name, now()))
    for key, value in fields.items():
        db.execute(f"UPDATE projects SET {key} = ? WHERE id = ?", (value, project_id))
    return project_id


def make_pr(project_id: int, repo: str = "acme/app", number: int = 1) -> dict:
    """A repo with one open PR and one pending finding."""
    existing = db.row("SELECT id FROM repos WHERE full_name = ?", (repo,))
    repo_id = existing["id"] if existing else db.execute(
        "INSERT INTO repos (full_name, project_id, added_at) VALUES (?, ?, ?)", (repo, project_id, now())
    )
    pr_id = db.execute(
        "INSERT INTO pull_requests (repo_id, number, title, author, head_sha, state, review_status, "
        "created_at, updated_at, last_viewed_at) VALUES (?, ?, 'Fix things', 'someone', 'abc123', 'open', "
        "'done', ?, ?, ?)",
        (repo_id, number, now(), now(), now()),
    )
    review_id = db.execute(
        "INSERT INTO reviews (pr_id, head_sha, status, started_at, finished_at) VALUES (?, 'abc123', 'done', ?, ?)",
        (pr_id, now(), now()),
    )
    finding_id = db.execute(
        "INSERT INTO findings (pr_id, review_id, head_sha, severity, path, line, title, body, in_diff, "
        "fingerprint, created_at) VALUES (?, ?, 'abc123', 'high', 'a.py', 3, 'Bug', 'It breaks', 1, 'fp', ?)",
        (pr_id, review_id, now()),
    )
    return {"repo_id": repo_id, "pr_id": pr_id, "finding_id": finding_id}


def add_member(user_id: int, project_id: int, role: str) -> None:
    db.execute("INSERT INTO memberships (user_id, project_id, role) VALUES (?, ?, ?)", (user_id, project_id, role))
