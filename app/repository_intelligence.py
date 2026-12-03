"""Find overlapping changed paths in current, reviewed pull request snapshots."""

import json

from . import db, review_impact

MAX_INDEXED_PATHS = 1000


def index_paths(conn, review_id: int, paths: list[str]) -> None:
    conn.executemany(
        "INSERT INTO review_paths (review_id, path) VALUES (?, ?)",
        [(review_id, path) for path in sorted(set(paths))[:MAX_INDEXED_PATHS]],
    )


def overlaps(pr_id: int, project_id: int) -> list[dict]:
    rows = db.rows(
        """
        WITH target AS (
            SELECT p.repo_id, v.id AS review_id
            FROM pull_requests p JOIN repos r ON r.id = p.repo_id
            JOIN reviews v ON v.id = (
                SELECT id FROM reviews WHERE pr_id = p.id AND status = 'done'
                  AND head_sha = p.head_sha ORDER BY id DESC LIMIT 1
            )
            WHERE p.id = :pr AND r.project_id = :project
        ), candidates AS (
            SELECT p.id, p.number, p.title,
                (SELECT id FROM reviews WHERE pr_id = p.id AND status = 'done'
                 AND head_sha = p.head_sha ORDER BY id DESC LIMIT 1) AS review_id
            FROM target JOIN pull_requests p ON p.repo_id = target.repo_id
            WHERE p.id != :pr AND p.state = 'open'
            ORDER BY p.updated_at DESC, p.id DESC LIMIT 100
        ), hits AS (
            SELECT c.id, c.number, c.title, other.path,
                ROW_NUMBER() OVER (PARTITION BY c.id ORDER BY other.path) AS path_position,
                COUNT(*) OVER (PARTITION BY c.id) AS overlap_count
            FROM target
            JOIN review_paths own ON own.review_id = target.review_id
            JOIN candidates c
            JOIN review_paths other ON other.review_id = c.review_id AND other.path = own.path
        )
        SELECT id, number, title, path, overlap_count FROM hits
        WHERE path_position <= 5
        ORDER BY overlap_count DESC, id DESC, path LIMIT 50
        """,
        {"pr": pr_id, "project": project_id},
    )
    result = {}
    for row in rows:
        pull = result.setdefault(row["id"], {
            "id": row["id"], "number": row["number"], "title": row["title"],
            "overlap_count": row["overlap_count"], "paths": [], "dependency_paths": [],
        })
        pull["paths"].append(row["path"])
        if review_impact.is_dependency_manifest(row["path"]):
            pull["dependency_paths"].append(row["path"])
    return list(result.values())[:10]


def historical_candidates(repo_id: int, project_id: int, paths: list[str], before: str | None) -> list[dict]:
    """Find previously merged PRs with evidence in the recorded final head."""
    return db.rows(
        """
        SELECT p.id, p.number, p.title, p.merged_at, v.head_sha,
               json_group_array(rp.path) AS paths, COUNT(*) AS match_count
        FROM pull_requests p JOIN repos r ON r.id = p.repo_id
        JOIN reviews v ON v.id = (
            SELECT id FROM reviews WHERE pr_id = p.id AND status = 'done'
            AND head_sha = p.head_sha ORDER BY id DESC LIMIT 1
        )
        JOIN review_paths rp ON rp.review_id = v.id
        WHERE p.repo_id = :repo_id AND r.project_id = :project_id AND p.merged = 1
          AND (:before IS NULL OR substr(p.merged_at, 1, 10) <= :before)
          AND rp.path IN (SELECT value FROM json_each(:paths))
        GROUP BY p.id ORDER BY match_count DESC, p.merged_at DESC, p.id DESC LIMIT 30
        """,
        {"repo_id": repo_id, "project_id": project_id, "paths": json.dumps(paths), "before": before},
    )
