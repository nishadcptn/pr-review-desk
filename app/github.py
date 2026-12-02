"""GitHub access through the gh CLI login and git already set up on this machine."""

import fcntl
import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from . import config


class GitHubError(RuntimeError):
    pass


class GitHubRejected(GitHubError):
    """An explicit client error from GitHub, before the requested write took effect."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def _run(
    cmd: list[str], *, input: str | None = None, cwd: Path | None = None, timeout: int = 180,
    env: dict[str, str] | None = None,
) -> str:
    try:
        proc = subprocess.run(
            cmd, input=input, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env
        )
    except subprocess.TimeoutExpired:
        raise GitHubError(f"Timed out after {timeout}s: {' '.join(cmd[:4])}")
    except FileNotFoundError:
        raise GitHubError(f"Command not found: {cmd[0]}")
    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout).strip()
        if cmd[1:4] == ["api", "-X", "POST"] and "--include" in cmd:
            status = re.match(r"HTTP/\S+ (400|401|403|404|422|429)\b", proc.stdout)
            if status:
                raise GitHubRejected(message, int(status[1]))
        raise GitHubError(message or f"{cmd[0]} exited with code {proc.returncode}")
    return proc.stdout


def gh(*args: str, input: str | None = None, token: str | None = None) -> str:
    # With a token, act as that person instead of the account gh is logged in as.
    env = {**os.environ, "GH_TOKEN": token} if token else None
    return _run([config.GH_BIN, *args], input=input, env=env)


def gh_api(
    path: str, *, method: str = "GET", payload: dict | None = None,
    token: str | None = None, include_status: bool = False,
) -> Any:
    args = ["api", "-X", method, path]
    if include_status:
        args.append("--include")
    if payload is not None:
        args += ["--input", "-"]
    out = gh(*args, input=json.dumps(payload) if payload is not None else None, token=token)
    if include_status:
        headers, separator, out = out.partition("\n\n")
        if not separator or not re.match(r"HTTP/\S+ 2[0-9]{2}\b", headers):
            raise GitHubError("GitHub returned an unexpected HTTP response")
    return json.loads(out) if out.strip() else None


def git(*args: str, cwd: Path | None = None, timeout: int = 600) -> str:
    # Authenticate git over HTTPS with the gh login, whatever the global git config says.
    return _run(
        [
            config.GIT_BIN,
            "-c", "credential.helper=",
            "-c", f"credential.helper=!{config.GH_BIN} auth git-credential",
            *args,
        ],
        cwd=cwd,
        timeout=timeout,
    )


# ---------------------------------------------------------------- REST API

_REPO_RE = re.compile(r"^(?:https?://github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")


def normalize_repo(value: str) -> str | None:
    m = _REPO_RE.match(value.strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def current_user() -> str:
    return gh_api("user")["login"]


def get_repo(full_name: str) -> dict:
    return gh_api(f"repos/{full_name}")


def list_open_prs(full_name: str) -> list[dict]:
    """Return all open PRs, or raise without returning a partial listing."""
    # Stable creation order avoids moving existing PRs between pages on updates.
    path = f"repos/{full_name}/pulls?state=open&per_page=100&sort=created&direction=asc"
    prs: dict[int, dict] = {}
    page = 1
    while True:
        batch = gh_api(f"{path}&page={page}")
        if not isinstance(batch, list):
            raise GitHubError("Unexpected open PR list response")
        for pr in batch:
            prs[pr["number"]] = pr
        if len(batch) < 100:
            return list(prs.values())
        page += 1


def get_pr(full_name: str, number: int) -> dict:
    return gh_api(f"repos/{full_name}/pulls/{number}")


def get_pr_diff(full_name: str, number: int) -> str:
    return gh("pr", "diff", str(number), "--repo", full_name, "--color", "never")


def post_inline_comment(
    full_name: str, number: int, commit_id: str, path: str, line: int, body: str, token: str | None = None
) -> str:
    res = gh_api(
        f"repos/{full_name}/pulls/{number}/comments",
        method="POST",
        payload={"body": body, "commit_id": commit_id, "path": path, "line": line, "side": "RIGHT"},
        token=token,
        include_status=True,
    )
    return res["html_url"]


def post_general_comment(full_name: str, number: int, body: str, token: str | None = None) -> str:
    res = gh_api(
        f"repos/{full_name}/issues/{number}/comments", method="POST",
        payload={"body": body}, token=token, include_status=True,
    )
    return res["html_url"]


def find_posted_comment(
    full_name: str, number: int, marker: str, login: str | None, token: str | None = None
) -> str | None:
    for endpoint in (f"pulls/{number}/comments", f"issues/{number}/comments"):
        output = gh("api", "--paginate", "--slurp", f"repos/{full_name}/{endpoint}?per_page=100", token=token)
        for page in json.loads(output):
            for comment in page:
                author = (comment.get("user") or {}).get("login") or ""
                if login and author.casefold() != login.casefold():
                    continue
                if (comment.get("body") or "").endswith(marker):
                    return comment["html_url"]
    return None


def approve_pr(full_name: str, number: int, commit_id: str, body: str, token: str | None = None) -> str:
    """Submit an approving review. GitHub refuses approvals of your own PR."""
    payload = {"event": "APPROVE", "commit_id": commit_id}
    if body:
        payload["body"] = body
    res = gh_api(f"repos/{full_name}/pulls/{number}/reviews", method="POST", payload=payload, token=token)
    return res["html_url"]


_ACTIVITY_FIELDS = """
    number state merged mergedAt closedAt updatedAt reviewDecision
    mergedBy { login }
    reviews(last: 100) { nodes { databaseId state body submittedAt url author { login __typename } } }
    comments(last: 100) { nodes { databaseId body createdAt url author { login __typename } } }
    reviewThreads(last: 50) {
      nodes {
        isResolved
        comments(first: 30) { nodes { databaseId body createdAt url path line originalLine author { login __typename } } }
      }
    }
"""

ACTIVITY_BATCH = 10


def fetch_pr_activity(full_name: str, numbers: list[int]) -> dict[int, dict]:
    """Reviews, comments and merge state for several PRs, one GraphQL request per batch."""
    owner, name = full_name.split("/", 1)
    result: dict[int, dict] = {}
    for i in range(0, len(numbers), ACTIVITY_BATCH):
        batch = numbers[i : i + ACTIVITY_BATCH]
        aliases = "\n".join(f"pr{n}: pullRequest(number: {n}) {{ {_ACTIVITY_FIELDS} }}" for n in batch)
        query = f"query($owner: String!, $name: String!) {{ repository(owner: $owner, name: $name) {{ {aliases} }} }}"
        res = gh_api("graphql", method="POST", payload={"query": query, "variables": {"owner": owner, "name": name}})
        repo = (res.get("data") or {}).get("repository") or {}
        for n in batch:
            if repo.get(f"pr{n}"):
                result[n] = repo[f"pr{n}"]
    return result


# ---------------------------------------------------------------- local checkout

def _slug(full_name: str) -> str:
    return full_name.replace("/", "__")


def clone_path(full_name: str) -> Path:
    return config.REPOS_DIR / _slug(full_name)


def ensure_clone(full_name: str) -> Path:
    path = clone_path(full_name)
    config.REPOS_DIR.mkdir(parents=True, exist_ok=True)
    with path.with_name(f"{path.name}.clone.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (path / ".git").exists():
            shutil.rmtree(path, ignore_errors=True)
            # Blobless clone: fetch file contents only as required.
            git(
                "clone", "--filter=blob:none", "--no-checkout",
                f"https://github.com/{full_name}.git", str(path), timeout=1800,
            )
    return path


@contextmanager
def pr_worktree(full_name: str, number: int, base_ref: str) -> Iterator[tuple[Path, str]]:
    """Check out the PR head in a temporary worktree. Yields (path, head_sha)."""
    repo = ensure_clone(full_name)
    run = uuid4().hex
    head_ref = f"refs/prr/{run}/head"
    base_snapshot = f"refs/prr/{run}/base"
    wt = config.WORKTREES_DIR / f"{_slug(full_name)}-{number}-{run}"
    config.WORKTREES_DIR.mkdir(parents=True, exist_ok=True)
    try:
        git(
            "fetch", "--no-tags", "origin",
            f"refs/pull/{number}/head:{head_ref}",
            f"refs/heads/{base_ref}:{base_snapshot}",
            cwd=repo,
        )
        head_sha = git("rev-parse", head_ref, cwd=repo).strip()
        git("worktree", "add", "--detach", str(wt), head_sha, cwd=repo)
        yield wt, head_sha
    finally:
        _remove_worktree(repo, wt)
        for ref in (head_ref, base_snapshot):
            try:
                git("update-ref", "-d", ref, cwd=repo)
            except GitHubError:
                pass


def _remove_worktree(repo: Path, wt: Path) -> None:
    if wt.exists():
        try:
            git("worktree", "remove", "--force", str(wt), cwd=repo)
        except GitHubError:
            shutil.rmtree(wt, ignore_errors=True)
    try:
        git("worktree", "prune", cwd=repo)
    except GitHubError:
        pass


def local_diff(worktree: Path, base_sha: str, head_sha: str) -> str:
    """Compute the pull request diff from immutable commit IDs."""
    return git(
        "diff", "--no-color", "--no-ext-diff", "--no-textconv",
        f"{base_sha}...{head_sha}", "--",
        cwd=worktree,
    )


# ---------------------------------------------------------------- diff parsing

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def commentable_lines(diff: str) -> dict[str, set[int]]:
    """Map each file in a unified diff to the new-file line numbers GitHub accepts inline comments on."""
    result: dict[str, set[int]] = {}
    path: str | None = None
    in_header = False
    new_line = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path, in_header = None, True
        elif in_header:
            if line.startswith("+++ "):
                target = line[4:].strip()
                path = target[2:] if target.startswith("b/") else None  # None for /dev/null
                if path is not None:
                    result.setdefault(path, set())
            elif line.startswith("@@"):
                in_header = False
                new_line = _hunk_start(line)
        elif line.startswith("@@"):
            new_line = _hunk_start(line)
        elif path is None:
            continue
        elif line.startswith("+") or line.startswith(" "):
            result[path].add(new_line)
            new_line += 1
    return result


def changed_files(worktree: Path, base_sha: str, head_sha: str) -> list[str]:
    """Get literal paths, including names Git quotes in unified diff headers."""
    paths = git(
        "diff", "--name-only", "-z", "--no-ext-diff", "--no-textconv",
        f"{base_sha}...{head_sha}", "--", cwd=worktree,
    )
    return [path for path in paths.split("\0") if path]


def _hunk_start(line: str) -> int:
    m = _HUNK_RE.match(line)
    return int(m.group(1)) if m else 0
