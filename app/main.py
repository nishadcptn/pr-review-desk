"""HTTP API and dashboard."""

import asyncio
import json
import logging
import shutil
import sqlite3
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, db, github
from .service import (
    ACTIVE_STATUSES, DecisionError, Service, accept_finding, approve_pr, compose_comment, decline_finding,
    now, restore_finding,
)

service = Service()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    await service.start()
    yield
    await service.stop()


app = FastAPI(title="PR Reviewer", lifespan=lifespan)

# The dashboard has no login, so it must not be usable from other web pages:
# - Only answer requests addressed to an allowed host name (blocks DNS rebinding).
# - Require a custom header on every request that changes something. Browsers won't let
#   another site add it to a cross-site request, so a page you visit can't make them.
WRITE_HEADER = "x-pr-reviewer"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def require_write_header(request: Request, call_next):
    if (
        request.method not in SAFE_METHODS
        and request.url.path.startswith("/api/")
        and request.headers.get(WRITE_HEADER) != "1"
    ):
        return JSONResponse({"detail": f"Missing {WRITE_HEADER} header"}, status_code=403)
    return await call_next(request)


app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.ALLOWED_HOSTS)

SEVERITY_ORDER = "CASE f.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END"

PENDING_COUNTS = """
    COALESCE(SUM(f.status = 'pending' AND f.severity = 'high'), 0)   AS pending_high,
    COALESCE(SUM(f.status = 'pending' AND f.severity = 'medium'), 0) AS pending_medium,
    COALESCE(SUM(f.status = 'pending' AND f.severity = 'low'), 0)    AS pending_low,
    COALESCE(SUM(f.status = 'posted'), 0)                            AS posted_count,
    COALESCE(SUM(f.status = 'declined'), 0)                          AS declined_count
"""


# Activity by other people (not bots) that arrived after you last opened the PR.
UNSEEN_ACTIVITY = """
    (SELECT COUNT(*) FROM pr_activity a
      WHERE a.pr_id = p.id AND a.is_mine = 0 AND a.is_bot = 0
        AND a.created_at > COALESCE(p.last_viewed_at, ''))
"""


# A finished review of the PR that you haven't seen yet: it completed after you last opened the PR.
NEW_REVIEW = """
    EXISTS (SELECT 1 FROM reviews v
             WHERE v.pr_id = p.id AND v.status != 'running'
               AND v.finished_at > COALESCE(p.last_viewed_at, ''))
"""


def _pr_out(pr: dict) -> dict:
    for key in ("approved_by", "changes_requested_by"):
        pr[key] = json.loads(pr[key]) if pr.get(key) else []
    return pr


# ---------------------------------------------------------------- status

@app.get("/api/status")
async def status():
    current = None
    if service.current_pr_id:
        current = db.row(
            "SELECT p.id, p.number, p.title, r.full_name FROM pull_requests p "
            "JOIN repos r ON r.id = p.repo_id WHERE p.id = ?",
            (service.current_pr_id,),
        )
    return {
        "gh_user": service.gh_user,
        "gh_error": service.gh_error,
        "claude_bin": config.CLAUDE_BIN,
        "data_dir": str(config.DATA_DIR),
        "last_poll_at": service.last_poll_at,
        "polling": service.polling,
        "current_review": current,
        "queued": len(service.queued_ids()),
        "prs_with_new_activity": db.row(
            f"SELECT COUNT(*) AS n FROM pull_requests p WHERE {UNSEEN_ACTIVITY} > 0"
        )["n"],
    }


@app.post("/api/poll")
async def poll_now():
    service.poll_now.set()
    return {"ok": True}


@app.get("/api/overview")
async def overview(attention_limit: int = 10, reviews_limit: int = 8, activity_limit: int = 12, days: int = 14):
    attention_limit, reviews_limit, activity_limit = (
        max(1, min(n, 200)) for n in (attention_limit, reviews_limit, activity_limit)
    )
    days = max(7, min(days, 90))
    totals = db.row(
        f"""
        SELECT
            (SELECT COUNT(*) FROM repos WHERE enabled = 1)              AS repos,
            (SELECT COUNT(*) FROM pull_requests WHERE state = 'open')   AS open_prs,
            {PENDING_COUNTS}
        FROM findings f
        """
    )
    attention = db.rows(
        f"""
        SELECT p.id, p.number, p.title, p.author, p.updated_at, r.full_name, {PENDING_COUNTS},
               {NEW_REVIEW} AS new_review
        FROM pull_requests p
        JOIN repos r ON r.id = p.repo_id
        JOIN findings f ON f.pr_id = p.id
        GROUP BY p.id
        HAVING SUM(f.status = 'pending') > 0
        ORDER BY pending_high DESC, pending_medium DESC, p.updated_at DESC
        LIMIT ?
        """,
        (attention_limit + 1,),
    )
    queued_ids = service.queued_ids()
    queue = db.rows(
        f"""
        SELECT p.id, p.number, p.title, p.review_status, r.full_name
        FROM pull_requests p JOIN repos r ON r.id = p.repo_id
        WHERE p.id IN ({",".join("?" * len(queued_ids)) or "NULL"}) OR p.review_status = 'reviewing'
        ORDER BY p.review_status = 'reviewing' DESC, p.id
        """,
        tuple(queued_ids),
    )
    recent = db.rows(
        """
        SELECT v.id, v.status, v.error, v.finding_count, v.cost_usd, v.duration_ms, v.started_at,
               v.finished_at, p.id AS pr_id, p.number, p.title, p.author, r.full_name,
               v.finished_at > COALESCE(p.last_viewed_at, '') AS is_new
        FROM reviews v
        JOIN pull_requests p ON p.id = v.pr_id
        JOIN repos r ON r.id = p.repo_id
        WHERE v.status != 'running'
        ORDER BY v.id DESC LIMIT ?
        """,
        (reviews_limit + 1,),
    )
    spend = db.row(
        "SELECT COALESCE(SUM(cost_usd), 0) AS cost_7d, COUNT(*) AS reviews_7d FROM reviews "
        "WHERE started_at >= datetime('now', '-7 days')"
    )
    activity = db.rows(
        """
        SELECT a.id, a.kind, a.author, a.is_bot, a.state, a.body, a.path, a.line, a.url, a.reply_to_mine,
               a.created_at, a.created_at > COALESCE(p.last_viewed_at, '') AS is_new,
               p.id AS pr_id, p.number, p.title, r.full_name
        FROM pr_activity a
        JOIN pull_requests p ON p.id = a.pr_id
        JOIN repos r ON r.id = p.repo_id
        WHERE a.is_mine = 0 AND a.is_bot = 0
        ORDER BY a.created_at DESC LIMIT ?
        """,
        (activity_limit + 1,),
    )
    return {
        "totals": {**totals, **spend},
        "attention": attention[:attention_limit],
        "queue": queue,
        "recent_reviews": recent[:reviews_limit],
        "recent_activity": activity[:activity_limit],
        # Whether each list was cut off, so the dashboard can offer "Show more".
        "more": {
            "attention": len(attention) > attention_limit,
            "reviews": len(recent) > reviews_limit,
            "activity": len(activity) > activity_limit,
        },
        "charts": _overview_charts(days),
    }


def _overview_charts(days: int) -> dict:
    since = f"-{days - 1} days"
    by_day = {
        r["day"]: r
        for r in db.rows(
            """
            SELECT substr(v.started_at, 1, 10) AS day, COUNT(*) AS reviews,
                   COALESCE(SUM(v.status = 'failed'), 0) AS failed,
                   COALESCE(SUM(v.finding_count), 0) AS findings,
                   COALESCE(SUM(v.cost_usd), 0) AS cost
            FROM reviews v
            WHERE substr(v.started_at, 1, 10) >= date('now', ?)
            GROUP BY day
            """,
            (since,),
        )
    }
    dates = db.rows(
        "WITH RECURSIVE d(day) AS (SELECT date('now', ?) UNION ALL "
        "SELECT date(day, '+1 day') FROM d WHERE day < date('now')) SELECT day FROM d",
        (since,),
    )
    daily = [
        {"day": d["day"], "reviews": 0, "failed": 0, "findings": 0, "cost": 0.0, **by_day.get(d["day"], {})}
        for d in dates
    ]
    severity = db.rows(
        "SELECT severity, COUNT(*) AS n FROM findings WHERE status != 'outdated' GROUP BY severity"
    )
    by_repo = db.rows(
        """
        SELECT r.id, r.full_name,
            (SELECT COUNT(*) FROM pull_requests p WHERE p.repo_id = r.id AND p.state = 'open') AS open_prs,
            (SELECT COUNT(*) FROM findings f JOIN pull_requests p ON p.id = f.pr_id
              WHERE p.repo_id = r.id AND f.status = 'pending') AS pending,
            (SELECT COUNT(*) FROM findings f JOIN pull_requests p ON p.id = f.pr_id
              WHERE p.repo_id = r.id AND f.status = 'posted') AS posted
        FROM repos r WHERE r.enabled = 1
        ORDER BY pending DESC, open_prs DESC, r.full_name COLLATE NOCASE
        LIMIT 8
        """
    )
    return {
        "daily": daily,
        "severity": {s["severity"]: s["n"] for s in severity},
        "by_repo": by_repo,
    }


# ---------------------------------------------------------------- repos

class AddRepo(BaseModel):
    repo: str
    review_existing: bool = False


class UpdateRepo(BaseModel):
    enabled: bool


@app.get("/api/repos")
async def list_repos():
    return db.rows(
        """
        SELECT r.*,
            (SELECT COUNT(*) FROM pull_requests p WHERE p.repo_id = r.id AND p.state = 'open') AS open_prs,
            (SELECT COUNT(*) FROM findings f JOIN pull_requests p ON p.id = f.pr_id
              WHERE p.repo_id = r.id AND f.status = 'pending') AS pending_findings,
            (SELECT COUNT(*) FROM findings f JOIN pull_requests p ON p.id = f.pr_id
              WHERE p.repo_id = r.id AND f.status = 'posted') AS posted_findings
        FROM repos r ORDER BY r.full_name COLLATE NOCASE
        """
    )


@app.post("/api/repos", status_code=201)
async def add_repo(body: AddRepo):
    name = github.normalize_repo(body.repo)
    if not name:
        raise HTTPException(400, "Use the form owner/repo or a github.com URL")
    try:
        info = await asyncio.to_thread(github.get_repo, name)
    except github.GitHubError as e:
        raise HTTPException(400, f"Can't access {name} with your gh login: {e}")
    try:
        repo_id = db.execute(
            "INSERT INTO repos (full_name, review_existing, added_at) VALUES (?, ?, ?)",
            (info["full_name"], int(body.review_existing), now()),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"{info['full_name']} is already being watched")
    service.poll_now.set()
    return db.row("SELECT * FROM repos WHERE id = ?", (repo_id,))


@app.patch("/api/repos/{repo_id}")
async def update_repo(repo_id: int, body: UpdateRepo):
    db.execute("UPDATE repos SET enabled = ? WHERE id = ?", (int(body.enabled), repo_id))
    repo = db.row("SELECT * FROM repos WHERE id = ?", (repo_id,))
    if not repo:
        raise HTTPException(404, "Repository not found")
    if body.enabled:
        service.poll_now.set()
    return repo


@app.delete("/api/repos/{repo_id}", status_code=204)
async def delete_repo(repo_id: int):
    repo = db.row("SELECT * FROM repos WHERE id = ?", (repo_id,))
    if not repo:
        raise HTTPException(404, "Repository not found")
    active = db.row(
        "SELECT 1 FROM pull_requests WHERE repo_id = ? AND review_status = 'reviewing'", (repo_id,)
    )
    if active:
        raise HTTPException(409, "A review is running for this repository; try again when it finishes")
    db.execute("DELETE FROM repos WHERE id = ?", (repo_id,))
    await asyncio.to_thread(shutil.rmtree, github.clone_path(repo["full_name"]), True)


# ---------------------------------------------------------------- pull requests

@app.get("/api/prs")
async def list_prs(repo_id: int | None = None, state: Literal["open", "closed", "all"] = "open"):
    where, params = [], []
    if repo_id is not None:
        where.append("p.repo_id = ?")
        params.append(repo_id)
    if state != "all":
        where.append("p.state = ?")
        params.append(state)
    prs = db.rows(
        f"""
        SELECT p.*, r.full_name, {PENDING_COUNTS}, {UNSEEN_ACTIVITY} AS new_activity,
               {NEW_REVIEW} AS new_review
        FROM pull_requests p
        JOIN repos r ON r.id = p.repo_id
        LEFT JOIN findings f ON f.pr_id = p.id
        {"WHERE " + " AND ".join(where) if where else ""}
        GROUP BY p.id
        ORDER BY p.updated_at DESC
        LIMIT 500
        """,
        tuple(params),
    )
    return [_pr_out(pr) for pr in prs]


@app.get("/api/prs/{pr_id}")
async def get_pr(pr_id: int):
    pr = db.row(
        f"SELECT p.*, r.full_name, {UNSEEN_ACTIVITY} AS new_activity, {NEW_REVIEW} AS new_review "
        "FROM pull_requests p JOIN repos r ON r.id = p.repo_id WHERE p.id = ?",
        (pr_id,),
    )
    if not pr:
        raise HTTPException(404, "Pull request not found")
    activity = db.rows(
        "SELECT a.*, a.created_at > COALESCE(?, '') AS is_new FROM pr_activity a "
        "WHERE a.pr_id = ? ORDER BY a.created_at DESC",
        (pr["last_viewed_at"], pr_id),
    )
    findings = db.rows(
        f"SELECT f.* FROM findings f WHERE f.pr_id = ? "
        f"ORDER BY f.status = 'outdated', {SEVERITY_ORDER}, f.path, f.line",
        (pr_id,),
    )
    for f in findings:
        f["draft_comment"] = compose_comment(f) if f["status"] == "pending" else None
    reviews = db.rows("SELECT * FROM reviews WHERE pr_id = ? ORDER BY id DESC LIMIT 20", (pr_id,))
    return {"pr": _pr_out(pr), "findings": findings, "reviews": reviews, "activity": activity}


@app.post("/api/prs/{pr_id}/seen")
async def mark_seen(pr_id: int):
    db.execute("UPDATE pull_requests SET last_viewed_at = ? WHERE id = ?", (now(), pr_id))
    return {"ok": True}


@app.post("/api/prs/{pr_id}/review")
async def review_pr(pr_id: int):
    pr = db.row("SELECT * FROM pull_requests WHERE id = ?", (pr_id,))
    if not pr:
        raise HTTPException(404, "Pull request not found")
    if pr["state"] != "open":
        raise HTTPException(409, "This PR is closed")
    if pr["review_status"] in ACTIVE_STATUSES:
        raise HTTPException(409, "A review is already queued or running")
    service.request_review(pr_id)
    return {"ok": True}


class ApprovePr(BaseModel):
    body: str = Field(default="", max_length=65536)


@app.post("/api/prs/{pr_id}/approve")
async def approve(pr_id: int, body: ApprovePr):
    result = await asyncio.to_thread(_decide, approve_pr, pr_id, body.body)
    service.poll_now.set()
    return result


# ---------------------------------------------------------------- findings

class AcceptFinding(BaseModel):
    body: str | None = Field(default=None, description="Edited comment text; omit to post the default")


def _decide(fn, *args):
    try:
        return fn(*args)
    except DecisionError as e:
        raise HTTPException(409, str(e))


@app.post("/api/findings/{finding_id}/accept")
def accept(finding_id: int, body: AcceptFinding):
    return _decide(accept_finding, finding_id, body.body)


@app.post("/api/findings/{finding_id}/decline")
def decline(finding_id: int):
    return _decide(decline_finding, finding_id)


@app.post("/api/findings/{finding_id}/restore")
def restore(finding_id: int):
    return _decide(restore_finding, finding_id)


@app.get("/api/history")
async def history(limit: int = 200):
    return db.rows(
        """
        SELECT f.id, f.severity, f.category, f.path, f.line, f.title, f.status, f.comment_url, f.decided_at,
               p.id AS pr_id, p.number, p.title AS pr_title, r.full_name
        FROM findings f
        JOIN pull_requests p ON p.id = f.pr_id
        JOIN repos r ON r.id = p.repo_id
        WHERE f.status IN ('posted', 'declined')
        ORDER BY f.decided_at DESC
        LIMIT ?
        """,
        (min(limit, 1000),),
    )


# ---------------------------------------------------------------- settings

class SettingsBody(BaseModel):
    poll_interval_seconds: int | None = Field(default=None, ge=30, le=3600)
    model: str | None = Field(default=None, max_length=100)
    effort: Literal["", "low", "medium", "high", "xhigh", "max"] | None = None
    review_drafts: bool | None = None


@app.get("/api/settings")
async def get_settings():
    return db.get_settings()


@app.put("/api/settings")
async def put_settings(body: SettingsBody):
    settings = db.update_settings(body.model_dump(exclude_none=True))
    service.poll_now.set()
    return settings


@app.post("/api/github/refresh")
async def refresh_github():
    await service.refresh_gh_user()
    return {"gh_user": service.gh_user, "gh_error": service.gh_error}


# ---------------------------------------------------------------- dashboard

if (config.FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
async def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    index = config.FRONTEND_DIST / "index.html"
    if not index.exists():
        return HTMLResponse(
            "<p>The dashboard hasn't been built yet. Run <code>npm install && npm run build</code> "
            "in the <code>frontend</code> folder.</p>",
            status_code=503,
        )
    static = config.FRONTEND_DIST / path
    if path and static.is_file() and static.resolve().is_relative_to(config.FRONTEND_DIST.resolve()):
        return FileResponse(static)
    return FileResponse(index)


def run() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(app, host=config.HOST, port=config.PORT)


if __name__ == "__main__":
    run()
