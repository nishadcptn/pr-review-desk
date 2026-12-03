"""HTTP API and dashboard."""

import asyncio
import json
import logging
import shutil
import sqlite3
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import access, ai_usage, auth, config, db, fix_proposals, github, jira, manage, pr_chat, repository_intelligence, review_drafts, review_mcp, review_providers, source_control
from .access import LOCAL_USER, User, audit, in_list, load_user, project_of, require, scope_ids
from .review_rules import ReviewRules, for_api
from .service import (
    ACTIVE_STATUSES, DecisionError, Poster, accept_finding, approve_pr, compose_comment, decline_finding, dismiss_finding,
    now, restore_finding, service,
)

log = logging.getLogger("pr_reviewer")


@asynccontextmanager
async def lifespan(app: FastAPI):
    for problem in config.problems():
        log.error("Configuration: %s", problem)
    if config.problems():
        raise SystemExit(1)
    db.init()
    await service.start()
    yield
    await service.stop()


app = FastAPI(title="PR Review Desk", lifespan=lifespan)

# The dashboard must not be usable from other web pages:
# - Only answer requests addressed to an allowed host name (blocks DNS rebinding).
# - Require a custom header on every request that changes something. Browsers won't let
#   another site add it to a cross-site request, so a page you visit can't make them.
WRITE_HEADER = "x-pr-reviewer"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# API paths that work without signing in.
PUBLIC_API = ("/api/auth/",)


@app.middleware("http")
async def authenticate(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/"):
        if not config.AUTH_ENABLED:
            request.state.user = LOCAL_USER
        else:
            user_id = auth.session_user_id(request)
            request.state.user = load_user(user_id) if user_id else None
            if request.state.user is None and not path.startswith(PUBLIC_API):
                return JSONResponse({"detail": "Sign in required"}, status_code=401)
    return await call_next(request)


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
app.include_router(auth.router)
app.include_router(manage.router)
app.include_router(review_mcp.router)


def current(request: Request) -> User:
    return request.state.user


SEVERITY_ORDER = "CASE f.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END"

PENDING_COUNTS = """
    COALESCE(SUM(f.status = 'pending' AND f.severity = 'high'), 0)   AS pending_high,
    COALESCE(SUM(f.status = 'pending' AND f.severity = 'medium'), 0) AS pending_medium,
    COALESCE(SUM(f.status = 'pending' AND f.severity = 'low'), 0)    AS pending_low,
    COALESCE(SUM(f.status = 'posted'), 0)                            AS posted_count,
    COALESCE(SUM(f.status = 'declined'), 0)                          AS declined_count
"""

# When the current user last opened PR p. Someone who never opened it sees activity as new
# from when the PR was first seen or they joined, whichever is later.
# Uses the :uid, :since and :me parameters from _viewer().
SEEN = """
    COALESCE(
        (SELECT pv.last_viewed_at FROM pr_views pv WHERE pv.pr_id = p.id AND pv.user_id = :uid),
        MAX(COALESCE(p.last_viewed_at, ''), :since)
    )
"""

# Activity by other people (not bots, not this service's account, not you) since you last opened the PR.
UNSEEN_ACTIVITY = f"""
    (SELECT COUNT(*) FROM pr_activity a
      WHERE a.pr_id = p.id AND a.is_mine = 0 AND a.is_bot = 0 AND lower(a.author) != :me
        AND a.created_at > {SEEN})
"""

# A finished review of the PR that you haven't seen yet: it completed after you last opened the PR.
NEW_REVIEW = f"""
    EXISTS (SELECT 1 FROM reviews v
             WHERE v.pr_id = p.id AND v.status != 'running' AND v.finished_at > {SEEN})
"""


def _viewer(user: User) -> dict:
    return {"uid": user.id, "since": user.created_at or "", "me": (user.github_login or "").lower()}


def _pr_out(pr: dict) -> dict:
    for key in ("approved_by", "changes_requested_by"):
        pr[key] = json.loads(pr[key]) if pr.get(key) else []
    return pr


def _decide(fn, *args):
    try:
        return fn(*args)
    except DecisionError as e:
        raise HTTPException(409, str(e))


def _poster(user: User, project: dict, *, approval: bool = False) -> Poster:
    """Post as the user's own GitHub account when connected, otherwise from the service's account."""
    if not config.AUTH_ENABLED:
        return Poster(login=service.gh_user)
    token = auth.github_token(user.id) if user.can_post_as_self else None
    if approval and project["require_own_github"] and not token:
        raise HTTPException(
            403, f"{project['name']} needs approvals from your own GitHub account. Connect GitHub on your Account page."
        )
    if token:
        return Poster(token=token, login=user.github_login, decided_by=user.label)
    return Poster(login=service.gh_user, on_behalf_of=user.label, decided_by=user.label)


# ---------------------------------------------------------------- you and the service

@app.get("/api/me")
async def me(request: Request):
    user = current(request)
    projects = access.visible_projects(user)
    return {
        "auth_enabled": config.AUTH_ENABLED,
        "user": {
            "id": user.id,
            "email": user.email,
            "name": user.label,
            "avatar_url": user.avatar_url,
            "is_admin": user.is_admin,
            "github_login": user.github_login,
            "can_post_as_self": user.can_post_as_self,
        },
        "projects": [
            {"id": p["id"], "name": p["name"], "paused": p["paused"], "role": access.role_in(user, p),
             "permissions": access.permissions(user, p)}
            for p in projects
        ],
        "github_connect": config.AUTH_ENABLED and bool(config.GITHUB_CLIENT_ID),
        "service_github_user": service.gh_user,
    }


@app.get("/api/status")
async def status(request: Request, project_id: int | None = None):
    user = current(request)
    ids = scope_ids(user, project_id)
    current_review = db.row(
        f"SELECT p.id, p.number, p.title, r.full_name FROM pull_requests p "
        f"JOIN repos r ON r.id = p.repo_id WHERE p.review_status = 'reviewing' "
        f"AND r.project_id IN {in_list(ids)} ORDER BY p.id LIMIT 1"
    )
    return {
        "gh_user": service.gh_user,
        "gh_error": service.gh_error,
        "claude_bin": config.CLAUDE_BIN if user.is_admin else None,
        "claude_auth": config.CLAUDE_AUTH,
        "data_dir": str(config.DATA_DIR) if user.is_admin else None,
        "last_poll_at": service.last_poll_at,
        "polling": service.polling,
        "current_review": current_review,
        "queued": db.row(
            f"SELECT COUNT(*) AS n FROM pull_requests p JOIN repos r ON r.id = p.repo_id "
            f"WHERE p.review_status = 'queued' AND r.project_id IN {in_list(ids)}"
        )["n"],
        "prs_with_new_activity": db.row(
            f"SELECT COUNT(*) AS n FROM pull_requests p JOIN repos r ON r.id = p.repo_id "
            f"WHERE r.project_id IN {in_list(ids)} AND {UNSEEN_ACTIVITY} > 0",
            _viewer(user),
        )["n"],
    }


@app.post("/api/poll")
async def poll_now(request: Request):
    user = current(request)
    if not any("triage" in access.permissions(user, p) for p in access.visible_projects(user)):
        raise HTTPException(403, "You don't have permission to start a check")
    service.poll_now.set()
    return {"ok": True}


@app.get("/api/overview")
async def overview(
    request: Request,
    project_id: int | None = None,
    attention_limit: int = 10,
    reviews_limit: int = 8,
    activity_limit: int = 12,
    days: int = 14,
):
    user = current(request)
    scope = in_list(scope_ids(user, project_id))
    attention_limit, reviews_limit, activity_limit = (
        max(1, min(n, 200)) for n in (attention_limit, reviews_limit, activity_limit)
    )
    days = max(7, min(days, 90))
    viewer = _viewer(user)

    totals = db.row(
        f"""
        SELECT
            (SELECT COUNT(*) FROM repos WHERE enabled = 1 AND project_id IN {scope})          AS repos,
            (SELECT COUNT(*) FROM pull_requests p JOIN repos r ON r.id = p.repo_id
              WHERE p.state = 'open' AND r.project_id IN {scope})                              AS open_prs,
            {PENDING_COUNTS}
        FROM findings f JOIN pull_requests p ON p.id = f.pr_id JOIN repos r ON r.id = p.repo_id
        WHERE r.project_id IN {scope}
        """
    )
    attention = db.rows(
        f"""
        SELECT p.id, p.number, p.title, p.author, p.updated_at, r.full_name, {PENDING_COUNTS},
               {NEW_REVIEW} AS new_review
        FROM pull_requests p
        JOIN repos r ON r.id = p.repo_id
        JOIN findings f ON f.pr_id = p.id
        WHERE r.project_id IN {scope}
        GROUP BY p.id
        HAVING SUM(f.status = 'pending') > 0
        ORDER BY pending_high DESC, pending_medium DESC, p.updated_at DESC
        LIMIT :limit
        """,
        {**viewer, "limit": attention_limit + 1},
    )
    queue = db.rows(
        f"""
        SELECT p.id, p.number, p.title, p.review_status, r.full_name
        FROM pull_requests p JOIN repos r ON r.id = p.repo_id
        WHERE p.review_status IN ('queued', 'reviewing')
          AND r.project_id IN {scope}
        ORDER BY p.review_status = 'reviewing' DESC, p.id
        """
    )
    recent = db.rows(
        f"""
        SELECT v.id, v.status, v.error, v.finding_count, v.cost_usd, v.duration_ms, v.started_at,
               v.finished_at, v.claude_auth, p.id AS pr_id, p.number, p.title, p.author, r.full_name,
               v.finished_at > {SEEN} AS is_new
        FROM reviews v
        JOIN pull_requests p ON p.id = v.pr_id
        JOIN repos r ON r.id = p.repo_id
        WHERE v.status != 'running' AND r.project_id IN {scope}
        ORDER BY v.id DESC LIMIT :limit
        """,
        {**viewer, "limit": reviews_limit + 1},
    )
    spend = db.row(
        f"SELECT COALESCE(SUM(v.cost_usd), 0) AS cost_7d, COUNT(*) AS reviews_7d FROM reviews v "
        f"JOIN pull_requests p ON p.id = v.pr_id JOIN repos r ON r.id = p.repo_id "
        f"WHERE v.started_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-7 days') AND r.project_id IN {scope}"
    )
    activity = db.rows(
        f"""
        SELECT a.id, a.kind, a.author, a.is_bot, a.state, a.body, a.path, a.line, a.url, a.reply_to_mine,
               a.created_at, a.created_at > {SEEN} AS is_new,
               p.id AS pr_id, p.number, p.title, r.full_name
        FROM pr_activity a
        JOIN pull_requests p ON p.id = a.pr_id
        JOIN repos r ON r.id = p.repo_id
        WHERE a.is_mine = 0 AND a.is_bot = 0 AND lower(a.author) != :me AND r.project_id IN {scope}
        ORDER BY a.created_at DESC LIMIT :limit
        """,
        {**viewer, "limit": activity_limit + 1},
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
        "charts": _overview_charts(days, scope),
    }


def _overview_charts(days: int, scope: str) -> dict:
    since = f"-{days - 1} days"
    by_day = {
        r["day"]: r
        for r in db.rows(
            f"""
            SELECT substr(v.started_at, 1, 10) AS day, COUNT(*) AS reviews,
                   COALESCE(SUM(v.status = 'failed'), 0) AS failed,
                   COALESCE(SUM(v.finding_count), 0) AS findings,
                   COALESCE(SUM(v.cost_usd), 0) AS cost
            FROM reviews v
            JOIN pull_requests p ON p.id = v.pr_id JOIN repos r ON r.id = p.repo_id
            WHERE substr(v.started_at, 1, 10) >= date('now', ?) AND r.project_id IN {scope}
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
        f"SELECT f.severity, COUNT(*) AS n FROM findings f JOIN pull_requests p ON p.id = f.pr_id "
        f"JOIN repos r ON r.id = p.repo_id WHERE f.status != 'outdated' AND r.project_id IN {scope} "
        f"GROUP BY f.severity"
    )
    by_repo = db.rows(
        f"""
        SELECT r.id, r.full_name,
            (SELECT COUNT(*) FROM pull_requests p WHERE p.repo_id = r.id AND p.state = 'open') AS open_prs,
            (SELECT COUNT(*) FROM findings f JOIN pull_requests p ON p.id = f.pr_id
              WHERE p.repo_id = r.id AND f.status = 'pending') AS pending,
            (SELECT COUNT(*) FROM findings f JOIN pull_requests p ON p.id = f.pr_id
              WHERE p.repo_id = r.id AND f.status = 'posted') AS posted
        FROM repos r WHERE r.enabled = 1 AND r.project_id IN {scope}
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
    project_id: int | None = None
    review_existing: bool = False


class UpdateRepo(BaseModel):
    enabled: bool | None = None
    project_id: int | None = None
    review_rules: ReviewRules | None = None


@app.get("/api/repos")
async def list_repos(request: Request, project_id: int | None = None):
    scope = in_list(scope_ids(current(request), project_id))
    return [for_api(repo) for repo in db.rows(
        f"""
        SELECT r.*, j.name AS project_name,
            (SELECT COUNT(*) FROM pull_requests p WHERE p.repo_id = r.id AND p.state = 'open') AS open_prs,
            (SELECT COUNT(*) FROM findings f JOIN pull_requests p ON p.id = f.pr_id
              WHERE p.repo_id = r.id AND f.status = 'pending') AS pending_findings,
            (SELECT COUNT(*) FROM findings f JOIN pull_requests p ON p.id = f.pr_id
              WHERE p.repo_id = r.id AND f.status = 'posted') AS posted_findings
        FROM repos r JOIN projects j ON j.id = r.project_id
        WHERE r.project_id IN {scope}
        ORDER BY r.full_name COLLATE NOCASE
        """
    )]


@app.post("/api/repos", status_code=201)
async def add_repo(request: Request, body: AddRepo):
    user = current(request)
    project_id = body.project_id
    if project_id is None:
        first = db.row("SELECT id FROM projects ORDER BY id LIMIT 1")
        if not first:
            raise HTTPException(400, "Create a project first")
        project_id = first["id"]
    require(user, project_id, "manage")
    normalized = source_control.normalize_repo(body.repo)
    if not normalized:
        raise HTTPException(400, "Use owner/repo or a GitHub, GitLab or Bitbucket Cloud URL")
    provider_name, name = normalized
    if not source_control.allowed(provider_name, name, project_id):
        raise HTTPException(403, "This repository is outside the project's configured source-control scope")
    try:
        info = await asyncio.to_thread(source_control.ADAPTERS[provider_name].get_repo, name)
    except github.GitHubError as error:
        if provider_name == "github":
            raise HTTPException(400, f"The service's GitHub account can't access {name}: {error}") from None
        raise HTTPException(400, "The source-control provider could not read this repository") from None
    except (RuntimeError, ValueError, KeyError, TypeError):
        raise HTTPException(400, "The source-control provider could not read this repository") from None
    existing = db.row(
        "SELECT j.name FROM repos r JOIN projects j ON j.id = r.project_id WHERE r.full_name = ?",
        (info["full_name"],),
    )
    if existing:
        raise HTTPException(409, f"{info['full_name']} is already in the {existing['name']} project")
    try:
        repo_id = db.execute(
            "INSERT INTO repos (full_name, project_id, review_existing, added_at, provider) VALUES (?, ?, ?, ?, ?)",
            (info["full_name"], project_id, int(body.review_existing), now(), provider_name),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"{info['full_name']} is already being watched")
    audit(user, "repo.add", project_id=project_id, detail={"repo": info["full_name"]})
    service.poll_now.set()
    return for_api(db.row("SELECT * FROM repos WHERE id = ?", (repo_id,)))


@app.patch("/api/repos/{repo_id}")
async def update_repo(request: Request, repo_id: int, body: UpdateRepo):
    user = current(request)
    project_id = project_of("repo", repo_id)
    require(user, project_id, "manage")
    destination = body.project_id if body.project_id is not None else project_id
    moving = destination != project_id
    if moving:
        require(user, destination, "manage")
        repo = db.row("SELECT provider, full_name FROM repos WHERE id = ?", (repo_id,))
        if not repo or not source_control.allowed(repo["provider"], repo["full_name"], destination):
            raise HTTPException(403, "This repository is outside the destination project's source-control scope")
    edit_rules = "review_rules" in body.model_fields_set
    rules = body.review_rules.model_dump_json() if body.review_rules else None
    with db.tx() as conn:
        row = conn.execute(
            "UPDATE repos SET project_id = ?, enabled = COALESCE(?, enabled), "
            "review_rules = CASE WHEN ? THEN ? ELSE review_rules END "
            "WHERE id = ? AND project_id = ? RETURNING *",
            (destination, body.enabled, moving or edit_rules, rules, repo_id, project_id),
        ).fetchone()
        if row is None:
            raise HTTPException(409, "The repository changed. Reload and try again.")
    if moving:
        audit(user, "repo.move", project_id=destination, detail={"repo_id": repo_id, "from": project_id})
    if edit_rules:
        audit(user, "repo.review_rules", project_id=destination, detail={"repo_id": repo_id})
    if body.enabled is not None:
        audit(user, "repo.enable" if body.enabled else "repo.pause", project_id=destination,
              detail={"repo_id": repo_id})
        if body.enabled:
            service.poll_now.set()
    return for_api(dict(row))


@app.delete("/api/repos/{repo_id}", status_code=204)
async def delete_repo(request: Request, repo_id: int):
    user = current(request)
    project_id = project_of("repo", repo_id)
    require(user, project_id, "manage")
    repo = db.row("SELECT * FROM repos WHERE id = ?", (repo_id,))
    active = db.row(
        "SELECT 1 FROM pull_requests WHERE repo_id = ? AND review_status = 'reviewing'", (repo_id,)
    )
    if active:
        raise HTTPException(409, "A review is running for this repository; try again when it finishes")
    db.execute("DELETE FROM repos WHERE id = ?", (repo_id,))
    audit(user, "repo.remove", project_id=project_id, detail={"repo": repo["full_name"]})
    if repo["provider"] == "github":
        await asyncio.to_thread(shutil.rmtree, github.clone_path(repo["full_name"]), True)


# ---------------------------------------------------------------- pull requests

INBOX_FILTERS = {
    "all": "1 = 1",
    "pending": "EXISTS (SELECT 1 FROM findings WHERE pr_id = p.id AND status = 'pending')",
    "review": NEW_REVIEW,
    "activity": f"({UNSEEN_ACTIVITY}) > 0",
    "approved": "json_array_length(COALESCE(p.approved_by, '[]')) > 0 AND NOT p.merged",
    "changes": "json_array_length(COALESCE(p.changes_requested_by, '[]')) > 0",
    "merged": "p.merged = 1",
}
INBOX_SORTS = {
    "updated": "p.updated_at DESC, p.id DESC",
    "oldest": "p.updated_at ASC, p.id ASC",
    "title": "p.title COLLATE NOCASE ASC, p.id ASC",
    "risk": "CASE json_extract(merge_risk, '$.level') WHEN 'elevated' THEN 0 WHEN 'standard' THEN 1 ELSE 2 END, "
            "p.updated_at DESC, p.id DESC",
    "urgency": "p.is_draft ASC, CASE p.review_decision WHEN 'CHANGES_REQUESTED' THEN 0 "
               "WHEN 'REVIEW_REQUIRED' THEN 1 WHEN 'APPROVED' THEN 3 ELSE 2 END, "
               "COALESCE(p.created_at, p.updated_at) ASC, p.id ASC",
}


@app.get("/api/prs")
async def list_prs(
    request: Request,
    project_id: int | None = None,
    repo_id: int | None = None,
    state: Literal["open", "closed", "all"] = "open",
    page: int | None = Query(default=None, ge=1, le=100_000),
    page_size: int = Query(default=30, ge=1, le=100),
    q: str = Query(default="", max_length=200),
    author: str = Query(default="", max_length=100),
    filter: Literal["all", "pending", "review", "activity", "approved", "changes", "merged"] = "all",
    review_status: Literal["new", "queued", "reviewing", "done", "failed", "skipped"] | None = None,
    sort: Literal["updated", "oldest", "title", "risk", "urgency"] = "updated",
):
    user = current(request)
    where, params = [f"r.project_id IN {in_list(scope_ids(user, project_id))}"], _viewer(user)
    if repo_id is not None:
        where.append("p.repo_id = :repo_id")
        params["repo_id"] = repo_id
    if state != "all":
        where.append("p.state = :state")
        params["state"] = state

    authors = []
    if page is not None:
        authors = db.rows(
            "SELECT p.author, COUNT(*) AS count FROM pull_requests p JOIN repos r ON r.id = p.repo_id "
            f"WHERE {' AND '.join(where)} AND p.author IS NOT NULL AND p.author != '' "
            "GROUP BY p.author ORDER BY count DESC, p.author COLLATE NOCASE LIMIT 1000", params,
        )
    if q.strip():
        where.append(
            "instr(lower(p.title || ' ' || r.full_name || ' #' || p.number || ' ' || COALESCE(p.author, '')), "
            "lower(:query)) > 0"
        )
        params["query"] = q.strip()
    if author:
        where.append("p.author = :author COLLATE NOCASE")
        params["author"] = author
    if review_status:
        where.append("p.review_status = :review_status")
        params["review_status"] = review_status
    where.append(INBOX_FILTERS[filter])
    order = INBOX_SORTS[sort]
    params["limit"] = page_size + 1 if page is not None else 500
    params["offset"] = ((page or 1) - 1) * page_size
    prs = db.rows(
        f"""
        WITH selected AS (
            SELECT p.*, r.full_name, r.project_id, r.provider, (
                SELECT json_extract(rv.impact, '$.merge_risk') FROM reviews rv
                WHERE rv.pr_id = p.id AND rv.head_sha = p.head_sha AND rv.status = 'done'
                ORDER BY rv.id DESC LIMIT 1
            ) AS merge_risk
            FROM pull_requests p JOIN repos r ON r.id = p.repo_id
            WHERE {" AND ".join(where)}
            ORDER BY {order}
            LIMIT :limit OFFSET :offset
        )
        SELECT p.*, {PENDING_COUNTS}, {UNSEEN_ACTIVITY} AS new_activity, {NEW_REVIEW} AS new_review
        FROM selected p
        LEFT JOIN findings f ON f.pr_id = p.id
        GROUP BY p.id
        ORDER BY {order}
        """,
        params,
    )
    for pr in prs:
        pr["merge_risk"] = json.loads(pr["merge_risk"]) if pr["merge_risk"] else None
    if page is None:
        return [_pr_out(pr) for pr in prs]
    return {
        "items": [_pr_out(pr) for pr in prs[:page_size]],
        "authors": authors,
        "page": page,
        "has_next": len(prs) > page_size,
    }


@app.get("/api/prs/{pr_id}")
async def get_pr(request: Request, pr_id: int):
    user = current(request)
    project = require(user, project_of("pr", pr_id), "view")
    viewer = _viewer(user)
    pr = db.row(
        f"SELECT p.*, r.full_name, r.project_id, r.provider, {UNSEEN_ACTIVITY} AS new_activity, {NEW_REVIEW} AS new_review, "
        f"{SEEN} AS my_last_viewed_at "
        "FROM pull_requests p JOIN repos r ON r.id = p.repo_id WHERE p.id = :pr_id",
        {**viewer, "pr_id": pr_id},
    )
    activity = db.rows(
        "SELECT a.*, a.created_at > :seen AS is_new, (a.is_mine = 1 OR lower(a.author) = :me) AS is_mine "
        "FROM pr_activity a WHERE a.pr_id = :pr_id ORDER BY a.created_at DESC",
        {"seen": pr["my_last_viewed_at"], "me": viewer["me"], "pr_id": pr_id},
    )
    findings = db.rows(
        f"""
        WITH recent AS (
            SELECT event.decision, item.category
            FROM finding_feedback event
            JOIN findings item ON item.id = event.finding_id
            JOIN pull_requests pull ON pull.id = item.pr_id
            JOIN repos repo ON repo.id = pull.repo_id
            WHERE event.project_id = :project AND repo.project_id = :project
              AND event.id = (SELECT MAX(id) FROM finding_feedback
                              WHERE finding_id = event.finding_id AND project_id = :project)
            ORDER BY event.id DESC LIMIT 100
        ), relevance AS (
            SELECT category, SUM(CASE decision WHEN 'accepted' THEN 1 WHEN 'rejected' THEN -1 ELSE 0 END) AS score
            FROM recent GROUP BY category
        )
        SELECT f.*,
            (SELECT decision FROM finding_feedback WHERE finding_id = f.id AND project_id = :project
             ORDER BY id DESC LIMIT 1) AS feedback_decision
        FROM findings f LEFT JOIN relevance ON relevance.category = f.category
        WHERE f.pr_id = :pr
        ORDER BY f.status = 'outdated', {SEVERITY_ORDER},
                 CASE WHEN f.status = 'pending' THEN COALESCE(relevance.score, 0) ELSE 0 END DESC,
                 f.path, f.line
        """,
        {"pr": pr_id, "project": project["id"]},
    )
    for f in findings:
        f["draft_comment"] = compose_comment(f) if f["status"] == "pending" else None
    reviews = db.rows("SELECT * FROM reviews WHERE pr_id = ? ORDER BY id DESC LIMIT 20", (pr_id,))
    for review in reviews:
        review["impact"] = json.loads(review["impact"]) if review["impact"] else None
        jira_data = json.loads(review["jira_assessment"]) if review["jira_assessment"] else None
        review["jira_assessment"] = jira.visible(jira_data, project["id"])
        review["qa_plan"] = json.loads(review["qa_plan"]) if review["qa_plan"] else None
        review["verification"] = json.loads(review["verification"]) if review["verification"] else None
    pr["last_viewed_at"] = pr.pop("my_last_viewed_at")
    permissions = access.permissions(user, project)
    is_github = pr["provider"] == "github"
    if not is_github:
        permissions = [permission for permission in permissions if permission not in ("post", "approve")]
    return {
        "pr": _pr_out(pr),
        "findings": findings,
        "reviews": reviews,
        "activity": activity,
        "project": {
            "id": project["id"],
            "name": project["name"],
            "require_own_github": bool(project["require_own_github"]),
        },
        "permissions": permissions,
        "fix_proposals_enabled": is_github and config.FIX_PROPOSALS_ENABLED and "post" in permissions,
        "related_pull_requests": repository_intelligence.overlaps(pr_id, project["id"]),
        "chat_enabled": is_github and config.PR_CHAT_ENABLED and "triage" in permissions,
    }


@app.get("/api/prs/{pr_id}/description-draft")
def get_pr_description_draft(request: Request, pr_id: int):
    project_id = project_of("pr", pr_id)
    require(current(request), project_id, "view")
    draft = review_drafts.pull_description(pr_id, project_id)
    return {"markdown": draft}


@app.get("/api/repos/{repo_id}/release-notes")
def get_release_notes(request: Request, repo_id: int, since: date, through: date | None = None):
    project_id = project_of("repo", repo_id)
    require(current(request), project_id, "view")
    if through and through < since:
        raise HTTPException(422, "The end date must follow the start date")
    draft, limited = review_drafts.release_notes(repo_id, project_id, since, through)
    return {"markdown": draft, "limited": limited}


class PrivateReviewNote(BaseModel):
    body: str = Field(max_length=8000)


@app.get("/api/prs/{pr_id}/private-note")
def get_private_review_note(request: Request, pr_id: int):
    user = current(request)
    project_id = project_of("pr", pr_id)
    require(user, project_id, "triage")
    note = db.row(
        "SELECT n.body FROM private_review_notes n JOIN pull_requests p ON p.id = n.pr_id "
        "JOIN repos r ON r.id = p.repo_id AND r.project_id = n.project_id "
        "WHERE n.pr_id = ? AND n.project_id = ? AND n.user_id IS ?",
        (pr_id, project_id, user.id or None),
    )
    return note or {"body": ""}


@app.put("/api/prs/{pr_id}/private-note")
def save_private_review_note(request: Request, pr_id: int, body: PrivateReviewNote):
    user = current(request)
    project_id = project_of("pr", pr_id)
    require(user, project_id, "triage")
    with db.tx() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute(
            "SELECT 1 FROM pull_requests p JOIN repos r ON r.id = p.repo_id WHERE p.id = ? AND r.project_id = ?",
            (pr_id, project_id),
        ).fetchone():
            raise HTTPException(409, "The pull request moved to another project")
        if body.body.strip():
            conn.execute(
                "INSERT INTO private_review_notes (pr_id, project_id, user_id, body) VALUES (?, ?, ?, ?) "
                "ON CONFLICT DO UPDATE SET body = excluded.body",
                (pr_id, project_id, user.id or None, body.body),
            )
        else:
            conn.execute(
                "DELETE FROM private_review_notes WHERE pr_id = ? AND project_id = ? AND user_id IS ?",
                (pr_id, project_id, user.id or None),
            )
    audit(user, "review.note.save", project_id=project_id, pr_id=pr_id)
    return {"body": body.body if body.body.strip() else ""}


class AskPullRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


@app.get("/api/prs/{pr_id}/chat")
def get_pr_chat(request: Request, pr_id: int):
    user = current(request)
    project_id = project_of("pr", pr_id)
    require(user, project_id, "triage")
    if not config.PR_CHAT_ENABLED or not _github_pr(pr_id):
        raise HTTPException(404, "PR chat is disabled")
    return pr_chat.history(pr_id, project_id, user.id)


@app.post("/api/prs/{pr_id}/chat")
def ask_pr_chat(request: Request, pr_id: int, body: AskPullRequest):
    user = current(request)
    project_id = project_of("pr", pr_id)
    require(user, project_id, "triage")
    if not config.PR_CHAT_ENABLED or not _github_pr(pr_id):
        raise HTTPException(404, "PR chat is disabled")
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Enter a question")
    try:
        return pr_chat.ask(pr_id, project_id, user, question)
    except (pr_chat.ChatBusy, ai_usage.BudgetExceeded) as error:
        raise HTTPException(429, str(error)) from None
    except pr_chat.SnapshotChanged as error:
        raise HTTPException(409, str(error)) from None
    except (github.GitHubError, review_providers.ReviewProviderError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "The review provider or GitHub could not answer") from None


class PrepareFixProposal(BaseModel):
    finding_ids: list[Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]] = Field(min_length=1, max_length=15)


class ConfirmFixProposal(BaseModel):
    confirmed: Literal[True]


def _github_pr(pr_id: int) -> bool:
    repo = db.row("SELECT r.provider FROM repos r JOIN pull_requests p ON p.repo_id = r.id WHERE p.id = ?", (pr_id,))
    return bool(repo and repo["provider"] == "github")


def _fix_access(request: Request, pr_id: int) -> tuple[User, dict]:
    user = current(request)
    project = require(user, project_of("pr", pr_id), "post")
    if not config.FIX_PROPOSALS_ENABLED or not _github_pr(pr_id):
        raise HTTPException(404, "Fix proposals are disabled")
    return user, project


def _fix_operation(fn, *args):
    try:
        return fn(*args)
    except fix_proposals.ProposalError as error:
        raise HTTPException(409, str(error)) from None
    except (github.GitHubError, KeyError, TypeError, ValueError):
        raise HTTPException(502, "GitHub could not complete the fix proposal operation") from None


@app.get("/api/prs/{pr_id}/fix-proposals")
def list_fix_proposals(request: Request, pr_id: int):
    _, project = _fix_access(request, pr_id)
    return fix_proposals.list_proposals(pr_id, project["id"])


@app.post("/api/prs/{pr_id}/fix-proposals")
def prepare_fix_proposal(request: Request, pr_id: int, body: PrepareFixProposal):
    user, project = _fix_access(request, pr_id)
    proposal = _fix_operation(fix_proposals.prepare, pr_id, project["id"], body.finding_ids)
    audit(user, "fix.preview", project_id=project["id"], pr_id=pr_id, detail={"proposal_id": proposal["id"]})
    return proposal


@app.post("/api/prs/{pr_id}/fix-proposals/{proposal_id}/{action}")
def confirm_fix_proposal(
    request: Request, pr_id: int, proposal_id: UUID, action: Literal["apply", "rollback", "follow-up"], body: ConfirmFixProposal,
):
    user, project = _fix_access(request, pr_id)
    poster = _poster(user, project)
    if config.AUTH_ENABLED and not poster.token:
        raise HTTPException(403, "Connect your own GitHub account before approving a fix")
    operation = {"apply": fix_proposals.apply, "rollback": fix_proposals.rollback,
                 "follow-up": fix_proposals.open_follow_up}[action]
    result = _fix_operation(operation, pr_id, project["id"], proposal_id.hex, poster.token)
    audit(user, f"fix.{action}", project_id=project["id"], pr_id=pr_id, detail={"proposal_id": proposal_id.hex})
    return result


@app.get("/api/prs/{pr_id}/files")
def get_pr_files(request: Request, pr_id: int, page: int = Query(default=1, ge=1, le=150)):
    project = require(current(request), project_of("pr", pr_id), "view")
    pr = db.row(
        "SELECT p.number, p.head_sha, r.full_name, r.provider FROM pull_requests p "
        "JOIN repos r ON r.id = p.repo_id WHERE p.id = ?",
        (pr_id,),
    )
    if not pr:
        raise HTTPException(404, "Pull request not found")

    repo, number = pr["full_name"], pr["number"]
    provider = pr["provider"]
    if not source_control.allowed(provider, repo, project["id"]):
        raise HTTPException(403, "This repository is outside the project's source-control scope")
    adapter = source_control.ADAPTERS[provider]
    try:
        before = adapter.get_pr(repo, number)
        if before["head"]["sha"] != pr["head_sha"]:
            raise HTTPException(409, "This pull request changed. Refresh after the next GitHub sync.")
        if provider == "github":
            files = github.gh_api(f"repos/{repo}/pulls/{number}/files?per_page=20&page={page}")
        else:
            available = adapter.files(repo, number)
            files = available[(page - 1) * 20:page * 20]
        after = adapter.get_pr(repo, number)
        if (before["head"]["sha"], before["base"]["sha"]) != (after["head"]["sha"], after["base"]["sha"]):
            raise HTTPException(409, "This pull request changed. Reload the diff.")
        total = before["changed_files"] if provider == "github" else len(available)
        has_next = page < 150 and total > page * 20
        return {
            "head_sha": pr["head_sha"],
            "has_next": has_next,
            "files": [
                {
                    "path": f["filename"], "status": f["status"],
                    "patch": (f.get("patch") or "")[:24000] or None,
                    "truncated": bool(f.get("truncated")) or len(f.get("patch") or "") > 24000,
                }
                for f in files
            ],
        }
    except (RuntimeError, KeyError, TypeError, ValueError):
        raise HTTPException(502, "The source provider could not load the changed files") from None


@app.post("/api/prs/{pr_id}/seen")
async def mark_seen(request: Request, pr_id: int):
    user = current(request)
    require(user, project_of("pr", pr_id), "view")
    db.execute(
        "INSERT INTO pr_views (user_id, pr_id, last_viewed_at) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, pr_id) DO UPDATE SET last_viewed_at = excluded.last_viewed_at",
        (user.id, pr_id, now()),
    )
    return {"ok": True}


@app.post("/api/prs/{pr_id}/review")
async def review_pr(request: Request, pr_id: int):
    user = current(request)
    project = require(user, project_of("pr", pr_id), "triage")
    if project["paused"]:
        raise HTTPException(409, f"The {project['name']} project is paused")
    pr = db.row("SELECT * FROM pull_requests WHERE id = ?", (pr_id,))
    if pr["state"] != "open":
        raise HTTPException(409, "This PR is closed")
    if pr["review_status"] in ACTIVE_STATUSES:
        raise HTTPException(409, "A review is already queued or running")
    _decide(service.request_review, pr_id)
    audit(user, "pr.review", project_id=project["id"], pr_id=pr_id)
    return {"ok": True}


class ApprovePr(BaseModel):
    body: str = Field(default="", max_length=65536)


@app.post("/api/prs/{pr_id}/approve")
async def approve(request: Request, pr_id: int, body: ApprovePr):
    user = current(request)
    project = require(user, project_of("pr", pr_id), "approve")
    poster = await asyncio.to_thread(_poster, user, project, approval=True)
    result = await asyncio.to_thread(_decide, approve_pr, pr_id, body.body, poster)
    audit(user, "pr.approve", project_id=project["id"], pr_id=pr_id,
          detail={"posted_as": poster.login, "url": result["url"]})
    service.poll_now.set()
    return {**result, "posted_as": poster.login}


# ---------------------------------------------------------------- findings

class AcceptFinding(BaseModel):
    body: str | None = Field(default=None, description="Edited comment text; omit to post the default")


@app.post("/api/findings/{finding_id}/accept")
def accept(request: Request, finding_id: int, body: AcceptFinding):
    user = current(request)
    project = require(user, project_of("finding", finding_id), "post")
    poster = _poster(user, project)
    finding, details = _decide(accept_finding, finding_id, body.body, poster, project["id"])
    if details is not None:
        audit(user, "finding.post", project_id=project["id"], pr_id=finding["pr_id"], finding_id=finding_id,
              detail=details)
    return finding


class FindingFeedback(BaseModel):
    reason: Literal["incorrect", "duplicate", "out_of_scope", "low_value"] | None = None


@app.post("/api/findings/{finding_id}/decline")
def decline(request: Request, finding_id: int, body: FindingFeedback | None = None):
    return _record_negative_feedback(request, finding_id, body, dismiss=False)


@app.post("/api/findings/{finding_id}/dismiss")
def dismiss(request: Request, finding_id: int, body: FindingFeedback | None = None):
    return _record_negative_feedback(request, finding_id, body, dismiss=True)


def _record_negative_feedback(request: Request, finding_id: int, body: FindingFeedback | None, *, dismiss: bool):
    user = current(request)
    project = require(user, project_of("finding", finding_id), "triage")
    operation = dismiss_finding if dismiss else decline_finding
    reason = body.reason if body else None
    finding, changed = _decide(operation, finding_id, user.label if config.AUTH_ENABLED else None, reason, project["id"])
    if changed:
        audit(user, "finding.dismiss" if dismiss else "finding.decline", project_id=project["id"],
              pr_id=finding["pr_id"], finding_id=finding_id, detail={"reason": reason} if reason else None)
    return finding


@app.post("/api/findings/{finding_id}/restore")
def restore(request: Request, finding_id: int):
    user = current(request)
    project = require(user, project_of("finding", finding_id), "triage")
    finding, changed = _decide(restore_finding, finding_id, project["id"])
    if changed:
        audit(user, "finding.restore", project_id=project["id"], pr_id=finding["pr_id"], finding_id=finding_id)
    return finding


@app.get("/api/repos/{repo_id}/historical-candidates")
def get_historical_candidates(
    request: Request, repo_id: int, paths: Annotated[list[str], Query(min_length=1, max_length=5)],
    before: date | None = None,
):
    project_id = project_of("repo", repo_id)
    require(current(request), project_id, "view")
    if any(not path.strip() or len(path) > 512 for path in paths):
        raise HTTPException(422, "Enter up to five repository-relative paths")
    rows = repository_intelligence.historical_candidates(
        repo_id, project_id, list(dict.fromkeys(paths)), before.isoformat() if before else None,
    )
    for row in rows:
        row["paths"] = sorted(json.loads(row["paths"]))
    return rows


@app.get("/api/history")
async def history(request: Request, project_id: int | None = None, limit: int = 200):
    scope = in_list(scope_ids(current(request), project_id))
    return db.rows(
        f"""
        SELECT f.id, f.severity, f.category, f.path, f.line, f.title, f.status, f.comment_url, f.decided_at,
               f.decided_by, f.posted_as, p.id AS pr_id, p.number, p.title AS pr_title, r.full_name
        FROM findings f
        JOIN pull_requests p ON p.id = f.pr_id
        JOIN repos r ON r.id = p.repo_id
        WHERE f.status IN ('posted', 'declined') AND r.project_id IN {scope}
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


@app.get("/api/ai-usage")
def get_ai_usage(request: Request):
    access.require_admin(current(request))
    return ai_usage.today()


@app.get("/api/settings")
async def get_settings():
    return db.get_settings()


@app.put("/api/settings")
async def put_settings(request: Request, body: SettingsBody):
    user = current(request)
    access.require_admin(user)
    changes = body.model_dump(exclude_none=True)
    settings = db.update_settings(changes)
    audit(user, "settings.update", detail=changes)
    service.poll_now.set()
    return settings


@app.post("/api/github/refresh")
async def refresh_github(request: Request):
    access.require_admin(current(request))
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
    problems = config.problems()
    for problem in problems:
        log.error("Configuration: %s", problem)
    if problems:
        raise SystemExit(1)
    uvicorn.run(app, host=config.HOST, port=config.PORT, proxy_headers=True, forwarded_allow_ips="127.0.0.1")


if __name__ == "__main__":
    run()
