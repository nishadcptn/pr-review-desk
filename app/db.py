"""SQLite storage. Each call opens its own connection, so it is safe from any thread."""

import json
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS repos (
    id                  INTEGER PRIMARY KEY,
    full_name           TEXT NOT NULL UNIQUE,
    enabled             INTEGER NOT NULL DEFAULT 1,
    review_existing     INTEGER NOT NULL DEFAULT 0,
    initial_scan_done   INTEGER NOT NULL DEFAULT 0,
    added_at            TEXT NOT NULL,
    last_polled_at      TEXT,
    last_error          TEXT
);

CREATE TABLE IF NOT EXISTS pull_requests (
    id              INTEGER PRIMARY KEY,
    repo_id         INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    number          INTEGER NOT NULL,
    title           TEXT NOT NULL,
    author          TEXT,
    url             TEXT,
    base_ref        TEXT,
    head_ref        TEXT,
    head_sha        TEXT NOT NULL,
    is_draft        INTEGER NOT NULL DEFAULT 0,
    state           TEXT NOT NULL DEFAULT 'open',     -- open | closed
    created_at      TEXT,
    updated_at      TEXT,
    -- new | queued | reviewing | done | failed | skipped
    review_status   TEXT NOT NULL DEFAULT 'new',
    reviewed_sha    TEXT,
    UNIQUE (repo_id, number)
);

CREATE TABLE IF NOT EXISTS reviews (
    id              INTEGER PRIMARY KEY,
    pr_id           INTEGER NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    head_sha        TEXT,
    status          TEXT NOT NULL,                    -- running | done | failed
    summary         TEXT,
    error           TEXT,
    finding_count   INTEGER,
    cost_usd        REAL,
    duration_ms     INTEGER,
    started_at      TEXT NOT NULL,
    finished_at     TEXT
);

CREATE TABLE IF NOT EXISTS fix_proposals (
    id             TEXT PRIMARY KEY,
    pr_id          INTEGER NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    project_id     INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    head_sha       TEXT NOT NULL,
    original_tree  TEXT NOT NULL,
    patch          TEXT NOT NULL,
    edits          TEXT NOT NULL,
    branch         TEXT NOT NULL,
    prepared_sha   TEXT,
    applied_sha    TEXT,
    rollback_sha   TEXT,
    rolled_back    INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fix_proposals_pr ON fix_proposals(pr_id, project_id, created_at);

CREATE TABLE IF NOT EXISTS review_paths (
    review_id  INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    path       TEXT NOT NULL,
    PRIMARY KEY (review_id, path)
);

CREATE TABLE IF NOT EXISTS ai_usage (
    id           INTEGER PRIMARY KEY,
    day          TEXT NOT NULL,
    provider     TEXT NOT NULL,
    operation    TEXT NOT NULL,
    status       TEXT NOT NULL,
    duration_ms  INTEGER,
    cost_usd     REAL
);
CREATE INDEX IF NOT EXISTS idx_ai_usage_day ON ai_usage(day);

CREATE TABLE IF NOT EXISTS private_review_notes (
    pr_id       INTEGER NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
    body        TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_review_note_scope
ON private_review_notes (pr_id, project_id, COALESCE(user_id, 0));

CREATE TABLE IF NOT EXISTS pr_chat_turns (
    id          INTEGER PRIMARY KEY,
    pr_id       INTEGER NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
    head_sha    TEXT NOT NULL,
    question    TEXT NOT NULL,
    answer      TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pr_chat_scope ON pr_chat_turns(pr_id, project_id, user_id, id);

CREATE TABLE IF NOT EXISTS findings (
    id              INTEGER PRIMARY KEY,
    pr_id           INTEGER NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    review_id       INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    head_sha        TEXT NOT NULL,
    severity        TEXT NOT NULL,                    -- high | medium | low
    category        TEXT,
    path            TEXT,
    line            INTEGER,
    title           TEXT NOT NULL,
    body            TEXT NOT NULL,
    suggestion      TEXT,
    in_diff         INTEGER NOT NULL DEFAULT 0,
    fingerprint     TEXT NOT NULL,
    -- pending | posted | declined | outdated
    status          TEXT NOT NULL DEFAULT 'pending',
    posted_body     TEXT,
    comment_url     TEXT,
    error           TEXT,
    created_at      TEXT NOT NULL,
    decided_at      TEXT
);

-- A committed claim protects against duplicate external posts across workers and restarts.
CREATE TABLE IF NOT EXISTS finding_posts (
    finding_id      INTEGER PRIMARY KEY REFERENCES findings(id) ON DELETE CASCADE,
    marker          TEXT NOT NULL,
    body            TEXT NOT NULL,
    edited          INTEGER NOT NULL,
    decided_by      TEXT,
    posted_as       TEXT
);

CREATE TABLE IF NOT EXISTS finding_feedback (
    id          INTEGER PRIMARY KEY,
    finding_id  INTEGER NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    decision    TEXT NOT NULL CHECK (decision IN ('accepted', 'rejected', 'dismissed', 'restored')),
    reason      TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_project ON finding_feedback(project_id, id);
CREATE INDEX IF NOT EXISTS idx_feedback_finding ON finding_feedback(finding_id, project_id, id);

CREATE INDEX IF NOT EXISTS idx_findings_pr ON findings(pr_id, status);
CREATE INDEX IF NOT EXISTS idx_reviews_pr ON reviews(pr_id);

-- What other people do on a PR on GitHub: reviews, comments, line comments.
-- Replaced wholesale on each sync, so edits and deletions on GitHub are reflected.
CREATE TABLE IF NOT EXISTS pr_activity (
    id              INTEGER PRIMARY KEY,
    pr_id           INTEGER NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    github_id       TEXT NOT NULL,
    kind            TEXT NOT NULL,                    -- review | comment | review_comment
    author          TEXT NOT NULL,
    is_mine         INTEGER NOT NULL DEFAULT 0,
    is_bot          INTEGER NOT NULL DEFAULT 0,
    state           TEXT,                             -- reviews: APPROVED | CHANGES_REQUESTED | COMMENTED | DISMISSED
    body            TEXT,
    path            TEXT,
    line            INTEGER,
    url             TEXT,
    reply_to_mine   INTEGER NOT NULL DEFAULT 0,       -- a reply in a thread you started
    thread_resolved INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_activity_pr ON pr_activity(pr_id, created_at);

CREATE TABLE IF NOT EXISTS settings (
    key     TEXT PRIMARY KEY,
    value   TEXT NOT NULL
);

-- A group of repositories with its own dashboard, settings and members.
CREATE TABLE IF NOT EXISTS projects (
    id                  INTEGER PRIMARY KEY,
    name                TEXT NOT NULL UNIQUE COLLATE NOCASE,
    description         TEXT NOT NULL DEFAULT '',
    paused              INTEGER NOT NULL DEFAULT 0,   -- stop polling and reviewing its repos
    auto_review         INTEGER NOT NULL DEFAULT 1,   -- 0: only review when someone asks
    roles_enabled       INTEGER NOT NULL DEFAULT 1,   -- 0: every signed-in user may review and post
    require_own_github  INTEGER NOT NULL DEFAULT 0,   -- approvals must come from the approver's own account
    model               TEXT,                         -- NULL: use the global setting
    effort              TEXT,
    review_drafts       INTEGER,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id                      INTEGER PRIMARY KEY,
    email                   TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name                    TEXT,
    avatar_url              TEXT,
    is_admin                INTEGER NOT NULL DEFAULT 0,
    disabled                INTEGER NOT NULL DEFAULT 0,
    created_at              TEXT NOT NULL,
    last_login_at           TEXT,
    -- The GitHub account this person posts as, once connected. Tokens are encrypted.
    github_login            TEXT,
    github_token            TEXT,
    github_refresh_token    TEXT,
    github_token_expires_at TEXT,
    github_scopes           TEXT
);

-- Which provider account signs in as which user.
CREATE TABLE IF NOT EXISTS identities (
    provider    TEXT NOT NULL,
    subject     TEXT NOT NULL,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (provider, subject)
);

CREATE TABLE IF NOT EXISTS memberships (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    role        TEXT NOT NULL,                        -- viewer | reviewer | approver | admin
    PRIMARY KEY (user_id, project_id)
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

-- Short-lived state for a sign-in that is in progress.
CREATE TABLE IF NOT EXISTS login_states (
    state       TEXT PRIMARY KEY,
    provider    TEXT NOT NULL,
    purpose     TEXT NOT NULL,                        -- login | connect
    nonce       TEXT NOT NULL,
    verifier    TEXT NOT NULL,
    user_id     INTEGER,
    next_path   TEXT,
    created_at  TEXT NOT NULL
);

-- When each person last opened each PR, for "new" markers. User 0 is the local user.
CREATE TABLE IF NOT EXISTS pr_views (
    user_id         INTEGER NOT NULL,
    pr_id           INTEGER NOT NULL REFERENCES pull_requests(id) ON DELETE CASCADE,
    last_viewed_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, pr_id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY,
    at          TEXT NOT NULL,
    user_id     INTEGER,
    actor       TEXT NOT NULL,
    action      TEXT NOT NULL,
    project_id  INTEGER,
    pr_id       INTEGER,
    finding_id  INTEGER,
    detail      TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log(at);
"""

# Columns added after the first release. init() adds any that an existing database lacks.
ADDED_COLUMNS = {
    "pull_requests": {
        "review_retries": "INTEGER NOT NULL DEFAULT 0",
        "review_decision": "TEXT",          # APPROVED | CHANGES_REQUESTED | REVIEW_REQUIRED | NULL
        "approved_by": "TEXT",              # JSON list of logins whose latest review approves
        "changes_requested_by": "TEXT",     # JSON list of logins whose latest review requests changes
        "merged": "INTEGER NOT NULL DEFAULT 0",
        "merged_by": "TEXT",
        "merged_at": "TEXT",
        "closed_at": "TEXT",
        "activity_synced_at": "TEXT",       # the PR's updated_at when its activity was last fetched
        "last_activity_at": "TEXT",         # newest activity by someone else
        # Before per-user tracking: when you last opened the PR. Now the point from which
        # activity counts as new for people who haven't opened the PR yet.
        "last_viewed_at": "TEXT",
    },
    "projects": {"review_rules": "TEXT", "mcp_scope": "TEXT"},
    "repos": {
        "provider": "TEXT NOT NULL DEFAULT 'github'",
        "review_rules": "TEXT",
        "project_id": "INTEGER REFERENCES projects(id)",
    },
    "fix_proposals": {"follow_up_number": "INTEGER"},
    "finding_posts": {"project_id": "INTEGER REFERENCES projects(id) ON DELETE SET NULL"},
    "findings": {
        "lifecycle": "TEXT",
        "previous_finding_id": "INTEGER REFERENCES findings(id) ON DELETE SET NULL",
        "decided_by": "TEXT",               # who posted or declined it
        "posted_as": "TEXT",                # the GitHub account it was posted from
    },
    "reviews": {
        "impact": "TEXT",
        "jira_assessment": "TEXT",
        "qa_plan": "TEXT",
        "verification": "TEXT",
        "lease_owner": "TEXT",
        "lease_until": "INTEGER",
        "claude_auth": "TEXT",              # login | api_key
    },
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "poll_interval_seconds": 90,
    "model": "",          # empty = Claude Code's default model
    "effort": "",         # empty = Claude Code's default effort
    "review_drafts": False,
}


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with tx() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        for table, columns in ADDED_COLUMNS.items():
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, decl in columns.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                    if name == "last_viewed_at":
                        # Activity from before this feature existed doesn't count as new.
                        conn.execute(f"UPDATE {table} SET last_viewed_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')")
        # Older databases can lack optional display columns.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(pull_requests)")}
        if {"repo_id", "state", "updated_at"} <= columns:
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_pr_inbox ON pull_requests(repo_id, state, updated_at, id)"
            )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_reviews_lease ON reviews(status, lease_until)")
        _migrate(conn)
        conn.execute("UPDATE projects SET mcp_scope = lower(hex(randomblob(16))) WHERE mcp_scope IS NULL")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_projects_mcp_scope ON projects(mcp_scope)")


def _migrate(conn: sqlite3.Connection) -> None:
    # There is always a project to add repositories to: a fresh install starts with "Default",
    # and repositories from before projects existed go into it.
    row = conn.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()
    project_id = row["id"] if row else conn.execute(
        "INSERT INTO projects (name, created_at) VALUES ('Default', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
    ).lastrowid
    conn.execute("UPDATE repos SET project_id = ? WHERE project_id IS NULL", (project_id,))
    # Keep the local user's "last opened" times from before they were tracked per user.
    conn.execute(
        "INSERT OR IGNORE INTO pr_views (user_id, pr_id, last_viewed_at) "
        "SELECT 0, id, last_viewed_at FROM pull_requests WHERE last_viewed_at IS NOT NULL"
    )
    conn.execute("DELETE FROM login_states WHERE created_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-1 hour')")
    conn.execute("DELETE FROM sessions WHERE expires_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now')")


def rows(sql: str, params: tuple | dict = ()) -> list[dict]:
    with tx() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def row(sql: str, params: tuple | dict = ()) -> dict | None:
    with tx() as conn:
        r = conn.execute(sql, params).fetchone()
        return dict(r) if r else None


def execute(sql: str, params: tuple | dict = ()) -> int:
    """Run a write statement and return lastrowid."""
    with tx() as conn:
        return conn.execute(sql, params).lastrowid


def get_settings() -> dict[str, Any]:
    settings = dict(DEFAULT_SETTINGS)
    for r in rows("SELECT key, value FROM settings"):
        if r["key"] in settings:
            settings[r["key"]] = json.loads(r["value"])
    return settings


def update_settings(changes: dict[str, Any]) -> dict[str, Any]:
    with tx() as conn:
        for key, value in changes.items():
            if key in DEFAULT_SETTINGS:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, json.dumps(value)),
                )
    return get_settings()
