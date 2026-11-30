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
"""

# Columns added after the first release. init() adds any that an existing database lacks.
ADDED_COLUMNS = {
    "pull_requests": {
        "review_decision": "TEXT",          # APPROVED | CHANGES_REQUESTED | REVIEW_REQUIRED | NULL
        "approved_by": "TEXT",              # JSON list of logins whose latest review approves
        "changes_requested_by": "TEXT",     # JSON list of logins whose latest review requests changes
        "merged": "INTEGER NOT NULL DEFAULT 0",
        "merged_by": "TEXT",
        "merged_at": "TEXT",
        "closed_at": "TEXT",
        "activity_synced_at": "TEXT",       # the PR's updated_at when its activity was last fetched
        "last_activity_at": "TEXT",         # newest activity by someone else
        "last_viewed_at": "TEXT",           # when you last opened the PR in the dashboard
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
