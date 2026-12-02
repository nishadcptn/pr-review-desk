"""Background work: polling watched repos, the review queue, and posting approved findings."""

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from . import db, github, reviewer

log = logging.getLogger("pr_reviewer")

ACTIVE_STATUSES = ("queued", "reviewing")


def now() -> str:
    # Same format GitHub uses, so timestamps from both compare correctly as strings.
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fingerprint(path: str | None, title: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    return hashlib.sha1(f"{path or ''}|{words}".encode()).hexdigest()


class Service:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[int] = asyncio.Queue()
        self.poll_now = asyncio.Event()
        self.current_pr_id: int | None = None
        self.last_poll_at: str | None = None
        self.polling = False
        self.gh_user: str | None = None
        self.gh_error: str | None = None
        self._queued: set[int] = set()
        self._tasks: list[asyncio.Task] = []

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        # Reviews cut short by a restart go back in the queue.
        db.execute("UPDATE pull_requests SET review_status = 'queued' WHERE review_status = 'reviewing'")
        db.execute(
            "UPDATE reviews SET status = 'failed', error = 'Interrupted by a restart', finished_at = ? "
            "WHERE status = 'running'",
            (now(),),
        )
        for r in db.rows("SELECT id FROM pull_requests WHERE review_status = 'queued' ORDER BY id"):
            self._put(r["id"])
        await self.refresh_gh_user()
        self._tasks = [asyncio.create_task(self._poll_loop()), asyncio.create_task(self._worker())]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def refresh_gh_user(self) -> None:
        try:
            self.gh_user = await asyncio.to_thread(github.current_user)
            self.gh_error = None
        except github.GitHubError as e:
            self.gh_user, self.gh_error = None, str(e)

    # ------------------------------------------------------------ queue

    def _put(self, pr_id: int) -> None:
        if pr_id not in self._queued:
            self._queued.add(pr_id)
            self.queue.put_nowait(pr_id)

    def request_review(self, pr_id: int) -> None:
        db.execute("UPDATE pull_requests SET review_status = 'queued' WHERE id = ?", (pr_id,))
        self._put(pr_id)

    def queued_ids(self) -> list[int]:
        return list(self._queued)

    # ------------------------------------------------------------ polling

    async def _poll_loop(self) -> None:
        while True:
            self.poll_now.clear()
            self.polling = True
            try:
                for pr_id in await asyncio.to_thread(self.poll_all):
                    self._put(pr_id)
            except Exception:
                log.exception("Polling failed")
            finally:
                self.polling = False
            interval = db.get_settings()["poll_interval_seconds"]
            try:
                await asyncio.wait_for(self.poll_now.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass

    def poll_all(self) -> list[int]:
        """Sync every enabled repo in an active project with GitHub. Returns PR ids that need a review."""
        settings = db.get_settings()
        to_review: list[int] = []
        repos = db.rows(
            "SELECT r.*, p.auto_review, COALESCE(p.review_drafts, ?) AS review_drafts "
            "FROM repos r JOIN projects p ON p.id = r.project_id WHERE r.enabled = 1 AND p.paused = 0",
            (int(settings["review_drafts"]),),
        )
        for repo in repos:
            try:
                to_review += self._poll_repo(repo, bool(repo["review_drafts"]), bool(repo["auto_review"]))
                db.execute(
                    "UPDATE repos SET last_polled_at = ?, last_error = NULL, initial_scan_done = 1 WHERE id = ?",
                    (now(), repo["id"]),
                )
            except Exception as e:
                log.warning("Polling %s failed: %s", repo["full_name"], e)
                db.execute(
                    "UPDATE repos SET last_polled_at = ?, last_error = ? WHERE id = ?",
                    (now(), str(e), repo["id"]),
                )
        self.last_poll_at = now()
        return to_review

    def _poll_repo(self, repo: dict, review_drafts: bool, auto_review: bool) -> list[int]:
        prs = github.list_open_prs(repo["full_name"])
        first_scan = not repo["initial_scan_done"]
        to_review: list[int] = []
        needs_activity: list[int] = []  # PR numbers whose reviews/comments changed on GitHub

        with db.tx() as conn:
            for p in prs:
                fields = {
                    "title": p["title"],
                    "author": (p.get("user") or {}).get("login"),
                    "url": p["html_url"],
                    "base_ref": p["base"]["ref"],
                    "head_ref": p["head"]["ref"],
                    "head_sha": p["head"]["sha"],
                    "is_draft": int(bool(p.get("draft"))),
                    "created_at": p["created_at"],
                    "updated_at": p["updated_at"],
                }
                wants_review = auto_review and (review_drafts or not fields["is_draft"])
                existing = conn.execute(
                    "SELECT * FROM pull_requests WHERE repo_id = ? AND number = ?",
                    (repo["id"], p["number"]),
                ).fetchone()

                if existing is None:
                    skip = (first_scan and not repo["review_existing"]) or not wants_review
                    status = "skipped" if skip else "queued"
                    pr_id = conn.execute(
                        "INSERT INTO pull_requests (repo_id, number, state, review_status, title, author, url, "
                        "base_ref, head_ref, head_sha, is_draft, created_at, updated_at, last_viewed_at) "
                        "VALUES (:repo_id, :number, 'open', :status, :title, :author, :url, "
                        ":base_ref, :head_ref, :head_sha, :is_draft, :created_at, :updated_at, :now)",
                        {**fields, "repo_id": repo["id"], "number": p["number"], "status": status, "now": now()},
                    ).lastrowid
                    if status == "queued":
                        to_review.append(pr_id)
                    needs_activity.append(p["number"])
                    continue

                status = existing["review_status"]
                if status not in ACTIVE_STATUSES and wants_review:
                    new_commits = fields["head_sha"] != existing["head_sha"]
                    became_ready = existing["is_draft"] and not fields["is_draft"]
                    if (new_commits or became_ready) and fields["head_sha"] != existing["reviewed_sha"]:
                        status = "queued"
                        to_review.append(existing["id"])
                if existing["activity_synced_at"] != fields["updated_at"]:
                    needs_activity.append(p["number"])
                conn.execute(
                    "UPDATE pull_requests SET title = :title, author = :author, url = :url, "
                    "base_ref = :base_ref, head_ref = :head_ref, head_sha = :head_sha, "
                    "is_draft = :is_draft, updated_at = :updated_at, state = 'open', review_status = :status "
                    "WHERE id = :id",
                    {**fields, "status": status, "id": existing["id"]},
                )

            # The open listing can miss PRs when records move between pages.
            open_numbers = {p["number"] for p in prs}
            missing_numbers = [
                r["number"]
                for r in conn.execute(
                    "SELECT number FROM pull_requests WHERE repo_id = ? AND state = 'open'",
                    (repo["id"],),
                )
                if r["number"] not in open_numbers
            ]
            # Confirm missing PRs through activity sync before marking them closed.
            # GitHub's paginated listing is not an atomic snapshot.
            needs_activity += missing_numbers
            conn.execute("UPDATE repos SET initial_scan_done = 1 WHERE id = ?", (repo["id"],))

        if needs_activity:
            self._sync_activity(repo, needs_activity)
        return to_review

    def _sync_activity(self, repo: dict, numbers: list[int]) -> None:
        me = (self.gh_user or "").lower()
        data = github.fetch_pr_activity(repo["full_name"], numbers)
        with db.tx() as conn:
            for number, pr in data.items():
                state = pr.get("state")
                if state not in ("OPEN", "CLOSED", "MERGED"):
                    continue
                row = conn.execute(
                    "SELECT id FROM pull_requests WHERE repo_id = ? AND number = ?", (repo["id"], number)
                ).fetchone()
                if not row:
                    continue
                items = _activity_items(pr, me)
                conn.execute("DELETE FROM pr_activity WHERE pr_id = ?", (row["id"],))
                conn.executemany(
                    "INSERT INTO pr_activity (pr_id, github_id, kind, author, is_mine, is_bot, state, body, path, "
                    "line, url, reply_to_mine, thread_resolved, created_at) VALUES "
                    "(:pr_id, :github_id, :kind, :author, :is_mine, :is_bot, :state, :body, :path, :line, :url, "
                    ":reply_to_mine, :thread_resolved, :created_at)",
                    [{**item, "pr_id": row["id"]} for item in items],
                )
                approved, changes = _review_verdicts(pr.get("reviews", {}).get("nodes", []))
                others = [i["created_at"] for i in items if not i["is_mine"]]
                conn.execute(
                    "UPDATE pull_requests SET review_decision = ?, approved_by = ?, changes_requested_by = ?, "
                    "merged = ?, merged_by = ?, merged_at = ?, closed_at = ?, activity_synced_at = ?, "
                    "last_activity_at = ?, state = ? WHERE id = ?",
                    (
                        pr.get("reviewDecision"),
                        json.dumps(approved),
                        json.dumps(changes),
                        int(bool(pr.get("merged"))),
                        (pr.get("mergedBy") or {}).get("login"),
                        pr.get("mergedAt"),
                        pr.get("closedAt"),
                        pr.get("updatedAt"),
                        max(others) if others else None,
                        "open" if state == "OPEN" else "closed",
                        row["id"],
                    ),
                )

    # ------------------------------------------------------------ reviewing

    async def _worker(self) -> None:
        while True:
            pr_id = await self.queue.get()
            self._queued.discard(pr_id)
            self.current_pr_id = pr_id
            try:
                await asyncio.to_thread(self.review_pr, pr_id)
            except Exception:
                log.exception("Review of PR id %s crashed", pr_id)
            finally:
                self.current_pr_id = None

    def review_pr(self, pr_id: int) -> None:
        pr = db.row(
            "SELECT p.*, r.full_name, j.model AS project_model, j.effort AS project_effort "
            "FROM pull_requests p JOIN repos r ON r.id = p.repo_id JOIN projects j ON j.id = r.project_id "
            "WHERE p.id = ?",
            (pr_id,),
        )
        if not pr or pr["review_status"] != "queued":
            return

        full_name, number = pr["full_name"], pr["number"]
        log.info("Reviewing %s#%s", full_name, number)
        db.execute("UPDATE pull_requests SET review_status = 'reviewing' WHERE id = ?", (pr_id,))
        review_id = db.execute(
            "INSERT INTO reviews (pr_id, head_sha, status, started_at) VALUES (?, ?, 'running', ?)",
            (pr_id, pr["head_sha"], now()),
        )
        settings = db.get_settings()
        model = pr["project_model"] if pr["project_model"] is not None else settings["model"]
        effort = pr["project_effort"] if pr["project_effort"] is not None else settings["effort"]

        try:
            live = github.get_pr(full_name, number)
            if live.get("state") == "closed":
                db.execute("UPDATE pull_requests SET state = 'closed' WHERE id = ?", (pr_id,))
                raise reviewer.ReviewError("The PR is no longer open")
            if live.get("state") != "open":
                raise reviewer.ReviewError("GitHub did not confirm that the PR is open")

            with github.pr_worktree(full_name, number, live["base"]["ref"]) as (worktree, head_sha):
                try:
                    diff = github.get_pr_diff(full_name, number)
                except github.GitHubError:
                    diff = github.local_diff(full_name, number)
                lines = github.commentable_lines(diff)
                prompt = reviewer.build_prompt(full_name, live, diff, github.changed_files(diff))
                result = reviewer.run_review(worktree, prompt, model=model, effort=effort)

            stored = self._store_findings(pr_id, review_id, head_sha, result["findings"], lines)
            db.execute(
                "UPDATE reviews SET status = 'done', head_sha = ?, summary = ?, finding_count = ?, "
                "cost_usd = ?, duration_ms = ?, claude_auth = ?, finished_at = ? WHERE id = ?",
                (
                    head_sha, result["summary"], stored, result["cost_usd"], result["duration_ms"],
                    result["claude_auth"], now(), review_id,
                ),
            )
            db.execute(
                "UPDATE pull_requests SET review_status = 'done', reviewed_sha = ?, head_sha = ? WHERE id = ?",
                (head_sha, head_sha, pr_id),
            )
            log.info("Reviewed %s#%s: %d new findings", full_name, number, stored)
        except Exception as e:
            log.warning("Review of %s#%s failed: %s", full_name, number, e)
            db.execute(
                "UPDATE reviews SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
                (str(e), now(), review_id),
            )
            db.execute("UPDATE pull_requests SET review_status = 'failed' WHERE id = ?", (pr_id,))

    def _store_findings(
        self, pr_id: int, review_id: int, head_sha: str, findings: list[dict], lines: dict[str, set[int]]
    ) -> int:
        """Replace still-pending findings with this review's, skipping ones you already decided on."""
        with db.tx() as conn:
            conn.execute("UPDATE findings SET status = 'outdated' WHERE pr_id = ? AND status = 'pending'", (pr_id,))
            decided = {
                r["fingerprint"]
                for r in conn.execute(
                    "SELECT fingerprint FROM findings WHERE pr_id = ? AND status IN ('posted', 'declined')",
                    (pr_id,),
                )
            }
            stored = 0
            for f in findings:
                fp = fingerprint(f["path"], f["title"])
                if fp in decided:
                    continue
                in_diff = bool(f["path"] and f["line"] and f["line"] in lines.get(f["path"], ()))
                conn.execute(
                    "INSERT INTO findings (pr_id, review_id, head_sha, severity, category, path, line, title, "
                    "body, suggestion, in_diff, fingerprint, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        pr_id, review_id, head_sha, f["severity"], f["category"], f["path"], f["line"],
                        f["title"], f["body"], f["suggestion"], int(in_diff), fp, now(),
                    ),
                )
                stored += 1
            return stored


# ---------------------------------------------------------------- GitHub activity

def _author(node: dict) -> tuple[str, bool]:
    author = node.get("author") or {}
    return author.get("login") or "ghost", author.get("__typename") == "Bot"


def _activity_items(pr: dict, me: str) -> list[dict]:
    """Flatten a PR's reviews, comments and line-comment threads into timeline items."""
    items = []

    def add(kind: str, node: dict, created_at: str, **extra) -> None:
        login, is_bot = _author(node)
        items.append({
            "github_id": f"{kind}-{node.get('databaseId')}",
            "kind": kind,
            "author": login,
            "is_mine": int(login.lower() == me),
            "is_bot": int(is_bot),
            "state": None,
            "body": node.get("body") or "",
            "path": None,
            "line": None,
            "url": node.get("url"),
            "reply_to_mine": 0,
            "thread_resolved": 0,
            "created_at": created_at,
            **extra,
        })

    for r in pr.get("reviews", {}).get("nodes", []):
        # A bare COMMENTED review is just the wrapper GitHub creates around line comments.
        if r["state"] == "PENDING" or (r["state"] == "COMMENTED" and not (r.get("body") or "").strip()):
            continue
        add("review", r, r["submittedAt"], state=r["state"])

    for c in pr.get("comments", {}).get("nodes", []):
        add("comment", c, c["createdAt"])

    for thread in pr.get("reviewThreads", {}).get("nodes", []):
        comments = thread.get("comments", {}).get("nodes", [])
        started_by_me = bool(comments) and _author(comments[0])[0].lower() == me
        for i, c in enumerate(comments):
            add(
                "review_comment", c, c["createdAt"],
                path=c.get("path"),
                line=c.get("line") or c.get("originalLine"),
                reply_to_mine=int(i > 0 and started_by_me and _author(c)[0].lower() != me),
                thread_resolved=int(bool(thread.get("isResolved"))),
            )
    return items


def _review_verdicts(reviews: list[dict]) -> tuple[list[str], list[str]]:
    """Who currently approves and who requests changes, from each reviewer's latest verdict."""
    latest: dict[str, str] = {}
    for r in sorted(reviews, key=lambda r: r.get("submittedAt") or ""):
        if r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[_author(r)[0]] = r["state"]
    approved = sorted(login for login, state in latest.items() if state == "APPROVED")
    changes = sorted(login for login, state in latest.items() if state == "CHANGES_REQUESTED")
    return approved, changes


# ---------------------------------------------------------------- human decisions

FINDING_WITH_PR = """
    SELECT f.*, p.number, p.repo_id, r.full_name
    FROM findings f
    JOIN pull_requests p ON p.id = f.pr_id
    JOIN repos r ON r.id = p.repo_id
    WHERE f.id = ?
"""


def compose_comment(f: dict) -> str:
    """The default text posted to GitHub for a finding; you can edit it before posting."""
    parts = [f"**[{f['severity'].capitalize()}] {f['title']}**", "", f["body"].strip()]
    if f.get("suggestion"):
        if f["in_diff"]:
            parts += ["", "```suggestion", f["suggestion"], "```"]
        else:
            parts += ["", "Suggested change:", "", "```", f["suggestion"], "```"]
    return "\n".join(parts)


class DecisionError(Exception):
    pass


@dataclass
class Poster:
    """Who a comment or approval is posted as."""

    token: str | None = None         # the person's own GitHub token; None posts from the service's account
    login: str | None = None         # the GitHub account it appears under, when known
    on_behalf_of: str | None = None  # credited in the text when posting from the service's account
    decided_by: str | None = None    # recorded in the dashboard


def _credit(text: str, poster: Poster) -> str:
    if poster.token or not poster.on_behalf_of:
        return text
    return f"{text}\n\n<sub>Posted by {poster.on_behalf_of} with PR Review Desk</sub>"


def accept_finding(finding_id: int, body: str | None, poster: Poster | None = None) -> dict:
    poster = poster or Poster()
    f = db.row(FINDING_WITH_PR, (finding_id,))
    if not f:
        raise DecisionError("Finding not found")
    if f["status"] != "pending":
        raise DecisionError(f"This finding is already {f['status']}")

    text = (body or "").strip() or compose_comment(f)
    sent = _credit(text, poster)
    try:
        url = None
        if f["in_diff"]:
            try:
                url = github.post_inline_comment(
                    f["full_name"], f["number"], f["head_sha"], f["path"], f["line"], sent, token=poster.token
                )
            except github.GitHubError as e:
                log.info("Inline comment rejected (%s); posting as a PR comment instead", e)
        if url is None:
            url = github.post_general_comment(f["full_name"], f["number"], _with_location(f, sent), token=poster.token)
    except github.GitHubError as e:
        db.execute("UPDATE findings SET error = ? WHERE id = ?", (str(e), finding_id))
        who = f"your GitHub account ({poster.login})" if poster.token else "GitHub"
        raise DecisionError(f"{who} rejected the comment: {e}")

    db.execute(
        "UPDATE findings SET status = 'posted', posted_body = ?, comment_url = ?, error = NULL, decided_at = ?, "
        "decided_by = ?, posted_as = ? WHERE id = ?",
        (text, url, now(), poster.decided_by, poster.login, finding_id),
    )
    return db.row("SELECT * FROM findings WHERE id = ?", (finding_id,))


def approve_pr(pr_id: int, body: str, poster: Poster | None = None) -> dict:
    poster = poster or Poster()
    pr = db.row(
        "SELECT p.*, r.full_name FROM pull_requests p JOIN repos r ON r.id = p.repo_id WHERE p.id = ?",
        (pr_id,),
    )
    if not pr:
        raise DecisionError("Pull request not found")
    if pr["state"] != "open":
        raise DecisionError("This pull request is closed")
    try:
        url = github.approve_pr(
            pr["full_name"], pr["number"], pr["head_sha"], _credit(body.strip(), poster).strip(), token=poster.token
        )
    except github.GitHubError as e:
        who = f"your GitHub account ({poster.login})" if poster.token else "GitHub"
        raise DecisionError(f"{who} rejected the approval: {e}")
    # Fetch the PR's reviews again on the next poll so the approval shows up.
    db.execute("UPDATE pull_requests SET activity_synced_at = NULL WHERE id = ?", (pr_id,))
    return {"url": url}


def _with_location(f: dict, text: str) -> str:
    if not f["path"]:
        return text
    anchor = f"#L{f['line']}" if f["line"] else ""
    label = f"{f['path']}:{f['line']}" if f["line"] else f["path"]
    link = f"https://github.com/{f['full_name']}/blob/{f['head_sha']}/{f['path']}{anchor}"
    return f"[`{label}`]({link})\n\n{text}"


def decline_finding(finding_id: int, decided_by: str | None = None) -> dict:
    return _set_status(finding_id, "declined", allowed_from=("pending",), decided_by=decided_by)


def restore_finding(finding_id: int) -> dict:
    return _set_status(finding_id, "pending", allowed_from=("declined",))


def _set_status(finding_id: int, status: str, allowed_from: tuple[str, ...], decided_by: str | None = None) -> dict:
    f = db.row("SELECT * FROM findings WHERE id = ?", (finding_id,))
    if not f:
        raise DecisionError("Finding not found")
    if f["status"] not in allowed_from:
        raise DecisionError(f"This finding is already {f['status']}")
    decided_at = now() if status != "pending" else None
    db.execute(
        "UPDATE findings SET status = ?, decided_at = ?, decided_by = ? WHERE id = ?",
        (status, decided_at, decided_by if status != "pending" else None, finding_id),
    )
    return db.row("SELECT * FROM findings WHERE id = ?", (finding_id,))


# The one running instance, shared by the API modules.
service = Service()
