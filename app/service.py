"""Background work: polling watched repos, the review queue, and posting approved findings."""

import asyncio
import hashlib
import json
import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from uuid import uuid4

from . import (
    ai_usage, config, db, github, jira, qa_plan, repository_intelligence, review_impact, review_providers,
    review_rules, review_verification, reviewer, source_control,
)

log = logging.getLogger("pr_reviewer")

ACTIVE_STATUSES = ("queued", "reviewing")
LEASE_SECONDS = 90
RETRY_LIMIT = 2


def now() -> str:
    # Same format GitHub uses, so timestamps from both compare correctly as strings.
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fingerprint(path: str | None, title: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    return hashlib.sha1(f"{path or ''}|{words}".encode()).hexdigest()


class Service:
    def __init__(self) -> None:
        self.poll_now = asyncio.Event()
        self.last_poll_at: str | None = None
        self.polling = False
        self.gh_user: str | None = None
        self.gh_error: str | None = None
        self._owner = uuid4().hex
        self._stopping = asyncio.Event()
        self._poll_task: asyncio.Task | None = None
        self._workers: list[asyncio.Task] = []

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        self._stopping.clear()
        self._recover_expired_reviews()
        await self.refresh_gh_user()
        self._poll_task = asyncio.create_task(self._poll_loop())
        self._workers = [asyncio.create_task(self._worker()) for _ in range(config.REVIEW_WORKERS)]

    async def stop(self) -> None:
        self._stopping.set()
        if self._poll_task:
            self._poll_task.cancel()
            await asyncio.gather(self._poll_task, return_exceptions=True)
        # Let active workers settle with their leases intact during a graceful shutdown.
        await asyncio.gather(*self._workers, return_exceptions=True)

    async def refresh_gh_user(self) -> None:
        try:
            self.gh_user = await asyncio.to_thread(github.current_user)
            self.gh_error = None
        except github.GitHubError as e:
            self.gh_user, self.gh_error = None, str(e)

    # ------------------------------------------------------------ queue

    def request_review(self, pr_id: int) -> None:
        with db.tx() as conn:
            updated = conn.execute(
                "UPDATE pull_requests SET review_status = 'queued', review_retries = 0 "
                "WHERE id = ? AND state = 'open' AND review_status NOT IN ('queued', 'reviewing')",
                (pr_id,),
            ).rowcount
        if not updated:
            raise DecisionError("This pull request cannot be queued again right now")

    def _recover_expired_reviews(self) -> None:
        with db.tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            expired = conn.execute(
                "SELECT p.id, p.state, p.review_retries FROM pull_requests p "
                "WHERE (p.review_status = 'reviewing' OR (p.review_status = 'queued' AND p.state = 'closed')) AND NOT EXISTS (SELECT 1 FROM reviews v "
                "WHERE v.pr_id = p.id AND v.status = 'running' AND v.lease_until > ?)",
                (int(time()),),
            ).fetchall()
            for row in expired:
                conn.execute(
                    "UPDATE reviews SET status = 'failed', error = ?, finished_at = ?, lease_until = NULL "
                    "WHERE pr_id = ? AND status = 'running'",
                    ("Interrupted review lease expired", now(), row["id"]),
                )
                status = "queued" if row["state"] == "open" and row["review_retries"] < RETRY_LIMIT else "failed"
                conn.execute(
                    "UPDATE pull_requests SET review_status = ?, review_retries = review_retries + 1 WHERE id = ?",
                    (status, row["id"]),
                )

    # ------------------------------------------------------------ polling

    async def _poll_loop(self) -> None:
        while True:
            self.poll_now.clear()
            self.polling = True
            try:
                await asyncio.to_thread(self.poll_all)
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
        provider_name = repo.get("provider", "github")
        if not source_control.allowed(provider_name, repo["full_name"], repo["project_id"]):
            raise github.GitHubError("Repository is outside its configured source-control scope")
        adapter = source_control.ADAPTERS[provider_name]
        prs = list({
            item["number"]: item for item in adapter.list_open_prs(repo["full_name"])
            if provider_name == "github" or item["state"] == "open"
        }.values())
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
                self._expire_findings(conn, existing["id"], fields["head_sha"])
                if existing["activity_synced_at"] != fields["updated_at"]:
                    needs_activity.append(p["number"])
                conn.execute(
                    "UPDATE pull_requests SET title = :title, author = :author, url = :url, "
                    "base_ref = :base_ref, head_ref = :head_ref, head_sha = :head_sha, "
                    "is_draft = :is_draft, updated_at = :updated_at, state = 'open', review_status = :status, "
                    "review_retries = CASE WHEN head_sha IS NOT :head_sha THEN 0 ELSE review_retries END "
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

        if needs_activity and provider_name == "github":
            self._sync_activity(repo, needs_activity)
        elif missing_numbers:
            self._reconcile_external(repo, adapter, missing_numbers)
        return to_review

    @staticmethod
    def _reconcile_external(repo: dict, adapter, numbers: list[int]) -> None:
        for number in numbers[:100]:
            try:
                item = adapter.get_pr(repo["full_name"], number)
            except (ValueError, KeyError, TypeError, RuntimeError):
                continue
            if item["state"] in ("closed", "merged"):
                db.execute(
                    "UPDATE pull_requests SET state = 'closed', merged = ? WHERE repo_id = ? AND number = ?",
                    (int(item["state"] == "merged"), repo["id"], number),
                )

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
        while not self._stopping.is_set():
            try:
                await asyncio.to_thread(self._recover_expired_reviews)
                job = db.row(
                    "SELECT p.id FROM pull_requests p JOIN repos r ON r.id = p.repo_id "
                    "JOIN projects j ON j.id = r.project_id WHERE p.review_status = 'queued' "
                    "AND p.state = 'open' AND NOT j.paused ORDER BY p.id LIMIT 1"
                )
                if job:
                    running = asyncio.create_task(asyncio.to_thread(self.review_pr, job["id"]))
                    while not running.done():
                        done, _ = await asyncio.wait({running}, timeout=15)
                        if not done:
                            db.execute(
                                "UPDATE reviews SET lease_until = ? WHERE pr_id = ? AND status = 'running' "
                                "AND lease_owner = ? AND lease_until > ?",
                                (int(time()) + LEASE_SECONDS, job["id"], self._owner, int(time())),
                            )
                    running.result()
            except Exception:
                log.exception("Review worker failed")
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass

    @staticmethod
    def _owns_review(conn, review_id: int) -> bool:
        return conn.execute(
            "SELECT 1 FROM reviews WHERE id = ? AND status = 'running' AND lease_until > ?",
            (review_id, int(time())),
        ).fetchone() is not None

    def review_pr(self, pr_id: int) -> bool:
        pr = db.row(
            "SELECT p.*, r.full_name, j.model AS project_model, j.effort AS project_effort, j.id AS review_project_id, "
            "r.review_rules AS repo_rules, j.review_rules AS project_rules, r.provider "
            "FROM pull_requests p JOIN repos r ON r.id = p.repo_id JOIN projects j ON j.id = r.project_id "
            "WHERE p.id = ?",
            (pr_id,),
        )
        if not pr or pr["review_status"] != "queued":
            return False

        full_name, number = pr["full_name"], pr["number"]
        source = pr["provider"]
        adapter = source_control.ADAPTERS[source]
        log.info("Reviewing %s#%s", full_name, number)
        with db.tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            active = conn.execute(
                "SELECT COUNT(*) FROM reviews WHERE status = 'running' AND lease_until > ?", (int(time()),)
            ).fetchone()[0]
            if active >= config.REVIEW_WORKERS:
                return False
            claimed = conn.execute(
                "UPDATE pull_requests SET review_status = 'reviewing' "
                "WHERE id = ? AND state = 'open' AND review_status = 'queued' AND head_sha IS ? "
                "AND EXISTS (SELECT 1 FROM repos r JOIN projects j ON j.id = r.project_id "
                "WHERE r.id = pull_requests.repo_id AND NOT j.paused)",
                (pr_id, pr["head_sha"]),
            ).rowcount
            if not claimed:
                current = conn.execute("SELECT review_status FROM pull_requests WHERE id = ?", (pr_id,)).fetchone()
                return bool(current and current["review_status"] == "queued")
            review_id = conn.execute(
                "INSERT INTO reviews (pr_id, head_sha, status, started_at, lease_owner, lease_until) "
                "VALUES (?, ?, 'running', ?, ?, ?)",
                (pr_id, pr["head_sha"], now(), self._owner, int(time()) + LEASE_SECONDS),
            ).lastrowid
        settings = db.get_settings()
        model = pr["project_model"] if pr["project_model"] is not None else settings["model"]
        effort = pr["project_effort"] if pr["project_effort"] is not None else settings["effort"]

        try:
            if not source_control.allowed(source, full_name, pr["review_project_id"]):
                raise review_providers.ReviewProviderError("Repository is outside its configured source-control scope")
            live = adapter.get_pr(full_name, number)
            if live.get("state") in ("closed", "merged"):
                with db.tx() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    if self._owns_review(conn, review_id):
                        conn.execute("UPDATE pull_requests SET state = 'closed' WHERE id = ?", (pr_id,))
                raise review_providers.ReviewProviderError("The PR is no longer open")
            if live.get("state") != "open":
                raise review_providers.ReviewProviderError("GitHub did not confirm that the PR is open")

            project_rules = review_rules.decode(pr["project_rules"])
            repo_rules = review_rules.decode(pr["repo_rules"])
            head_sha = live["head"]["sha"]
            base_sha = live["base"]["sha"]
            if not all(source_control.validate_head(source, sha) for sha in (head_sha, base_sha)):
                raise review_providers.ReviewProviderError("GitHub returned invalid commit IDs")
            if head_sha != pr["head_sha"]:
                return self._requeue_snapshot(pr_id, review_id, pr["head_sha"], head_sha, source)

            with self._review_snapshot(source, adapter, full_name, number, live) as (worktree, fetched_sha, external_files):
                if fetched_sha != head_sha:
                    latest = adapter.get_pr(full_name, number)
                    if latest.get("state") == "open":
                        return self._requeue_snapshot(pr_id, review_id, head_sha, latest["head"]["sha"], source)
                    raise review_providers.ReviewProviderError("The PR is no longer open")
                if external_files is None:
                    versioned = review_rules.read_versioned(worktree, base_sha)
                    repo_rules = review_rules.effective_repository(repo_rules, versioned)
                    diff = github.local_diff(worktree, base_sha, head_sha)
                    paths = github.changed_files(worktree, base_sha, head_sha)
                else:
                    diff = source_control.external_diff(external_files)
                    paths = [item["filename"] for item in external_files]
                lines = github.commentable_lines(diff)
                impact = review_impact.analyze(paths)
                if external_files is None:
                    imports = review_impact.python_imports(worktree, head_sha, paths)
                    if imports is not None:
                        impact["python_imports"] = imports
                    test_imports = review_impact.python_imports(worktree, head_sha, paths, tests=True)
                    if test_imports is not None:
                        impact["python_test_imports"] = test_imports
                    documentation = review_impact.documentation_drift(worktree, head_sha, paths, diff)
                    if documentation:
                        impact["documentation_drift"] = documentation
                provider = review_providers.get_provider(config.REVIEW_PROVIDER)
                prompt = reviewer.build_prompt(
                    full_name, live, diff, paths,
                    reads_worktree=provider.capabilities.reads_worktree and source == "github",
                    preferences=(project_rules.instructions, repo_rules.instructions),
                )
                result = ai_usage.run(config.REVIEW_PROVIDER, "review", provider.review, review_providers.ReviewRequest(
                    worktree, prompt, model, effort if provider.capabilities.accepts_effort else "", source == "github",
                ))
            proposed_checks = qa_plan.validate(result.qa_plan, paths)
            verified, verification = review_verification.check(result.findings, diff)
            risk = review_impact.assess_merge_risk(paths, impact, verified)
            if risk is not None:
                impact["merge_risk"] = risk
            jira_assessment = jira.assess(pr["review_project_id"], live, diff, provider, model)

            latest = adapter.get_pr(full_name, number)
            if latest.get("state") != "open":
                raise review_providers.ReviewProviderError("GitHub no longer confirms that the PR is open")
            if (latest["head"]["sha"], latest["base"]["sha"]) != (head_sha, base_sha):
                return self._requeue_snapshot(pr_id, review_id, head_sha, latest["head"]["sha"], source)

            with db.tx() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if not self._owns_review(conn, review_id):
                    return False
                current = conn.execute("SELECT head_sha, state FROM pull_requests WHERE id = ?", (pr_id,)).fetchone()
                if not current or current["state"] != "open":
                    raise review_providers.ReviewProviderError("The PR is no longer open locally")
                if current["head_sha"] != head_sha:
                    self._expire_findings(conn, pr_id, current["head_sha"])
                    self._mark_snapshot_superseded(conn, pr_id, review_id)
                    return True
                findings = review_rules.keep_findings(verified, project_rules, repo_rules)
                stored = self._write_findings(
                    conn, pr_id, review_id, head_sha, findings, lines, scopes=(project_rules, repo_rules),
                )
                repository_intelligence.index_paths(conn, review_id, paths)
                conn.execute(
                    "UPDATE reviews SET status = 'done', lease_until = NULL, summary = ?, finding_count = ?, impact = ?, "
                    "jira_assessment = ?, qa_plan = ?, verification = ?, "
                    "cost_usd = ?, duration_ms = ?, claude_auth = ?, finished_at = ? WHERE id = ?",
                    (result.summary, stored, json.dumps(impact),
                     json.dumps(jira_assessment) if jira_assessment else None, json.dumps(proposed_checks), json.dumps(verification) if verification else None,
                     result.cost_usd, result.duration_ms,
                     result.auth_mode, now(), review_id),
                )
                conn.execute(
                    "UPDATE pull_requests SET review_status = 'done', reviewed_sha = ? WHERE id = ?",
                    (head_sha, pr_id),
                )
            log.info("Reviewed %s#%s: %d new findings", full_name, number, stored)
        except Exception as e:
            log.warning("Review of %s#%s failed: %s", full_name, number, e)
            with db.tx() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if self._owns_review(conn, review_id):
                    conn.execute(
                        "UPDATE reviews SET status = 'failed', error = ?, finished_at = ?, lease_until = NULL WHERE id = ?",
                        (str(e), now(), review_id),
                    )
                    conn.execute("UPDATE pull_requests SET review_status = 'failed' WHERE id = ?", (pr_id,))
        return False

    @staticmethod
    @contextmanager
    def _review_snapshot(source: str, adapter, name: str, number: int, live: dict):
        if source == "github":
            with github.pr_worktree(name, number, live["base"]["ref"]) as (worktree, head):
                yield worktree, head, None
            return
        files = adapter.files(name, number)
        if any(item.get("truncated") for item in files):
            raise review_providers.ReviewProviderError("The source provider did not expose the complete diff")
        checked = adapter.get_pr(name, number)
        if checked["state"] != "open":
            raise review_providers.ReviewProviderError("The source provider no longer reports an open pull request")
        if checked["base"]["sha"] != live["base"]["sha"]:
            raise review_providers.ReviewProviderError("The source provider base snapshot changed")
        with TemporaryDirectory(prefix="prr-external-") as worktree:
            yield Path(worktree), checked["head"]["sha"], files

    def _requeue_snapshot(self, pr_id: int, review_id: int, head_sha: str, latest_sha: str,
                          source: str = "github") -> bool:
        if not source_control.validate_head(source, latest_sha):
            raise review_providers.ReviewProviderError("GitHub returned an invalid head commit")
        with db.tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not self._owns_review(conn, review_id):
                return False
            conn.execute("UPDATE pull_requests SET head_sha = ? WHERE id = ? AND head_sha IS ?",
                         (latest_sha, pr_id, head_sha))
            current = conn.execute("SELECT head_sha FROM pull_requests WHERE id = ?", (pr_id,)).fetchone()
            if current:
                self._expire_findings(conn, pr_id, current["head_sha"])
            self._mark_snapshot_superseded(conn, pr_id, review_id)
        return True

    @staticmethod
    def _expire_findings(conn, pr_id: int, head_sha: str) -> None:
        conn.execute(
            "UPDATE findings SET status = 'outdated' WHERE pr_id = ? AND status = 'pending' AND head_sha IS NOT ? "
            "AND id NOT IN (SELECT finding_id FROM finding_posts)", (pr_id, head_sha),
        )

    @staticmethod
    def _mark_snapshot_superseded(conn, pr_id: int, review_id: int) -> None:
        conn.execute("UPDATE reviews SET status = 'failed', error = ?, finished_at = ?, lease_until = NULL WHERE id = ?",
                     ("The pull request snapshot changed during review", now(), review_id))
        conn.execute("UPDATE pull_requests SET review_status = 'queued' WHERE id = ?", (pr_id,))

    def _store_findings(
        self, pr_id: int, review_id: int, head_sha: str, findings: list[dict], lines: dict[str, set[int]]
    ) -> int:
        """Replace still-pending findings with this review's, skipping ones you already decided on."""
        with db.tx() as conn:
            return self._write_findings(conn, pr_id, review_id, head_sha, findings, lines)

    @staticmethod
    def _write_findings(conn, pr_id: int, review_id: int, head_sha: str,
                        findings: list[dict], lines: dict[str, set[int]], *,
                        scopes: tuple[review_rules.ReviewRules, review_rules.ReviewRules] | None = None) -> int:
        previous = conn.execute(
            "SELECT id, fingerprint, path, line, category, severity, status, "
            "EXISTS (SELECT 1 FROM finding_posts WHERE finding_id = f.id) AS posting "
            "FROM findings f WHERE pr_id = ? AND review_id = "
            "(SELECT id FROM reviews WHERE pr_id = ? AND status = 'done' AND id < ? ORDER BY id DESC LIMIT 1) "
            "ORDER BY id",
            (pr_id, pr_id, review_id),
        ).fetchall()
        conn.execute(
            "UPDATE findings SET status = 'outdated' WHERE pr_id = ? AND status = 'pending' "
            "AND id NOT IN (SELECT finding_id FROM finding_posts)", (pr_id,),
        )
        seen: set[tuple[str, str, int | None]] = set()
        current = []
        for finding in findings:
            fp = fingerprint(finding["path"], finding["title"])
            key = (fp, finding["category"], finding["line"])
            if key not in seen:
                current.append((fp, finding))
                seen.add(key)

        matches = {}
        used: set[int] = set()
        for index, (fp, finding) in enumerate(current):
            exact = next((row for row in previous if row["id"] not in used and
                          (row["fingerprint"], row["category"], row["line"]) ==
                          (fp, finding["category"], finding["line"])), None)
            if exact:
                matches[index] = exact
                used.add(exact["id"])

        # Follow a shifted line only when one unmatched finding exists on each side.
        for index, (fp, finding) in enumerate(current):
            if index in matches:
                continue
            candidates = [row for row in previous if row["id"] not in used
                          and (row["fingerprint"], row["category"]) == (fp, finding["category"])]
            remaining = sum(
                1 for other_index, (other_fp, other) in enumerate(current)
                if other_index not in matches and (other_fp, other["category"]) == (fp, finding["category"])
            )
            if len(candidates) == remaining == 1:
                matches[index] = candidates[0]
                used.add(candidates[0]["id"])

        eligible = review_rules.keep_findings(previous, *scopes) if scopes else previous
        for prior in eligible:
            if prior["id"] not in used:
                conn.execute("UPDATE findings SET lifecycle = 'resolved' WHERE id = ?", (prior["id"],))

        stored = 0
        for index, (fp, f) in enumerate(current):
            prior = matches.get(index)
            decided = bool(prior and (prior["status"] in ("posted", "declined") or prior["posting"]))
            if prior and not decided:
                # A previous observation may be hidden because its ancestor was decided.
                decided = conn.execute(
                    """WITH RECURSIVE history(id, previous_finding_id, status) AS (
                        SELECT id, previous_finding_id, status FROM findings WHERE id = ?
                        UNION ALL
                        SELECT f.id, f.previous_finding_id, f.status
                        FROM findings f JOIN history h ON f.id = h.previous_finding_id
                    )
                    SELECT 1 FROM history WHERE status IN ('posted', 'declined')
                    OR id IN (SELECT finding_id FROM finding_posts) LIMIT 1""",
                    (prior["id"],),
                ).fetchone() is not None
            if prior is None:
                decided = conn.execute(
                    "SELECT 1 FROM findings WHERE pr_id = ? AND fingerprint = ? AND category IS ? AND line IS ? "
                    "AND (status IN ('posted', 'declined') OR id IN (SELECT finding_id FROM finding_posts)) LIMIT 1",
                    (pr_id, fp, f["category"], f["line"]),
                ).fetchone() is not None
            in_diff = bool(f["path"] and f["line"] and f["line"] in lines.get(f["path"], ()))
            conn.execute(
                "INSERT INTO findings (pr_id, review_id, head_sha, severity, category, path, line, title, "
                "body, suggestion, in_diff, fingerprint, created_at, status, lifecycle, previous_finding_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    pr_id, review_id, head_sha, f["severity"], f["category"], f["path"], f["line"],
                    f["title"], f["body"], f["suggestion"], int(in_diff), fp, now(),
                    "outdated" if decided else "pending", "persistent" if prior else "new",
                    prior["id"] if prior else None,
                ),
            )
            stored += not decided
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
    SELECT f.*, p.number, p.repo_id, p.head_sha AS current_head_sha, r.full_name, r.project_id, r.provider
    FROM findings f
    JOIN pull_requests p ON p.id = f.pr_id
    JOIN repos r ON r.id = p.repo_id
    WHERE f.id = ?
"""


def compose_comment(f: dict) -> str:
    """The default text posted to GitHub for a finding; you can edit it before posting."""
    parts = [f"**[{f['severity'].capitalize()}] {f['title']}**", "", f["body"].strip()]
    if f.get("suggestion"):
        longest = max((len(match.group()) for match in re.finditer(r"`+", f["suggestion"])), default=0)
        fence = "`" * max(3, longest + 1)
        if f["in_diff"]:
            parts += ["", fence + "suggestion", f["suggestion"], fence]
        else:
            parts += ["", "Suggested change:", "", fence, f["suggestion"], fence]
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


def accept_finding(
    finding_id: int, body: str | None, poster: Poster | None = None, project_id: int | None = None,
) -> tuple[dict, dict | None]:
    poster = poster or Poster()
    with db.tx() as conn:
        conn.execute("BEGIN IMMEDIATE")
        f = conn.execute(FINDING_WITH_PR, (finding_id,)).fetchone()
        if not f or (project_id is not None and f["project_id"] != project_id):
            raise DecisionError("Finding not found in this project")
        if f["provider"] != "github":
            raise DecisionError("External posting is supported only for GitHub repositories")
        if f["status"] == "posted":
            return _finding(conn, finding_id), None
        if f["status"] != "pending":
            raise DecisionError(f"This finding is already {f['status']}")

        post = conn.execute("SELECT * FROM finding_posts WHERE finding_id = ?", (finding_id,)).fetchone()
        if post is None:
            if f["head_sha"] != f["current_head_sha"]:
                raise DecisionError("This finding belongs to an earlier pull request commit")
            text = (body or "").strip() or compose_comment(dict(f))
            marker = f"<!-- pr-review-desk:{uuid4().hex} -->"
            conn.execute(
                "INSERT INTO finding_posts (finding_id, marker, body, edited, decided_by, posted_as, project_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (finding_id, marker, text, int(body is not None), poster.decided_by, poster.login, f["project_id"]),
            )

    if post is not None:
        try:
            url = github.find_posted_comment(f["full_name"], f["number"], post["marker"], post["posted_as"], poster.token)
        except (github.GitHubError, ValueError, KeyError, TypeError):
            url = None
        if url is None:
            raise DecisionError("Posting is in progress or its outcome could not be confirmed. Retry to check GitHub.")
        return _finish_finding_post(finding_id, post["marker"], url)

    finding = dict(f)
    sent = f"{_credit(text, poster)}\n\n{marker}"
    try:
        url = None
        if finding["in_diff"]:
            try:
                url = github.post_inline_comment(
                    finding["full_name"], finding["number"], finding["head_sha"],
                    finding["path"], finding["line"], sent, token=poster.token,
                )
            except github.GitHubRejected as error:
                if error.status != 422:
                    raise
        if url is None:
            url = github.post_general_comment(
                finding["full_name"], finding["number"], _with_location(finding, sent), token=poster.token,
            )
    except github.GitHubRejected:
        with db.tx() as conn:
            conn.execute("DELETE FROM finding_posts WHERE finding_id = ? AND marker = ?", (finding_id, marker))
            conn.execute(
                "UPDATE findings SET error = ? WHERE id = ? AND status = 'pending'",
                ("GitHub rejected the comment. Check your GitHub permissions or edit the comment before retrying.",
                 finding_id),
            )
        raise DecisionError("GitHub rejected the comment. You can retry.")
    except (github.GitHubError, ValueError, KeyError, TypeError):
        raise DecisionError("GitHub did not confirm the post. Retry to check GitHub before any further action.")

    if not url:
        raise DecisionError("GitHub did not return a comment URL. Retry to check GitHub.")
    return _finish_finding_post(finding_id, marker, url)


def _finding(conn, finding_id: int) -> dict:
    row = conn.execute("SELECT * FROM findings WHERE id = ?", (finding_id,)).fetchone()
    if row is None:
        raise DecisionError("Finding not found")
    return dict(row)


def _finish_finding_post(finding_id: int, marker: str, url: str) -> tuple[dict, dict | None]:
    with db.tx() as conn:
        conn.execute("BEGIN IMMEDIATE")
        post = conn.execute(
            "SELECT body, edited, decided_by, posted_as, project_id FROM finding_posts WHERE finding_id = ? AND marker = ?",
            (finding_id, marker),
        ).fetchone()
        if post is None:
            finding = _finding(conn, finding_id)
            if finding["status"] != "posted":
                raise DecisionError("Finding post is no longer active")
            return finding, None
        conn.execute(
            "UPDATE findings SET status = 'posted', posted_body = ?, comment_url = ?, error = NULL, decided_at = ?, "
            "decided_by = ?, posted_as = ? WHERE id = ?",
            (post["body"], url, now(), post["decided_by"], post["posted_as"], finding_id),
        )
        if post["project_id"] is not None:
            _record_feedback(conn, finding_id, post["project_id"], "accepted", "edited" if post["edited"] else None)
        conn.execute("DELETE FROM finding_posts WHERE finding_id = ?", (finding_id,))
        return _finding(conn, finding_id), {
            "posted_as": post["posted_as"], "edited": bool(post["edited"]), "url": url,
        }


def approve_pr(pr_id: int, body: str, poster: Poster | None = None) -> dict:
    poster = poster or Poster()
    pr = db.row(
        "SELECT p.*, r.full_name, r.provider FROM pull_requests p JOIN repos r ON r.id = p.repo_id WHERE p.id = ?",
        (pr_id,),
    )
    if not pr:
        raise DecisionError("Pull request not found")
    if pr["provider"] != "github":
        raise DecisionError("External approval is supported only for GitHub repositories")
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


def decline_finding(
    finding_id: int, decided_by: str | None = None, reason: str | None = None, project_id: int | None = None,
) -> tuple[dict, bool]:
    return _set_status(finding_id, "rejected", decided_by, reason, project_id)


def dismiss_finding(
    finding_id: int, decided_by: str | None = None, reason: str | None = None, project_id: int | None = None,
) -> tuple[dict, bool]:
    return _set_status(finding_id, "dismissed", decided_by, reason, project_id)


def restore_finding(finding_id: int, project_id: int | None = None) -> tuple[dict, bool]:
    return _set_status(finding_id, "restored", None, None, project_id)


def _record_feedback(conn, finding_id: int, project_id: int, decision: str, reason: str | None) -> None:
    conn.execute(
        "INSERT INTO finding_feedback (finding_id, project_id, decision, reason, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (finding_id, project_id, decision, reason, now()),
    )


def _set_status(
    finding_id: int, decision: str, decided_by: str | None, reason: str | None, project_id: int | None,
) -> tuple[dict, bool]:
    restoring = decision == "restored"
    status, allowed_from = ("pending", "declined") if restoring else ("declined", "pending")
    with db.tx() as conn:
        conn.execute("BEGIN IMMEDIATE")
        f = conn.execute(FINDING_WITH_PR, (finding_id,)).fetchone()
        if not f or (project_id is not None and f["project_id"] != project_id):
            raise DecisionError("Finding not found in this project")
        if conn.execute("SELECT 1 FROM finding_posts WHERE finding_id = ?", (finding_id,)).fetchone():
            raise DecisionError("Posting is in progress or its outcome could not be confirmed")
        if f["status"] == status:
            return _finding(conn, finding_id), False
        if f["status"] != allowed_from:
            raise DecisionError(f"This finding is already {f['status']}")
        conn.execute(
            "UPDATE findings SET status = ?, decided_at = ?, decided_by = ?, error = NULL WHERE id = ?",
            (status, None if restoring else now(), decided_by, finding_id),
        )
        _record_feedback(conn, finding_id, f["project_id"], decision, reason)
        return _finding(conn, finding_id), True


# The one running instance, shared by the API modules.
service = Service()
