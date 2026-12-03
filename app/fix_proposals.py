"""Preview and explicitly apply bounded finding suggestions to a separate branch."""

import base64
import binascii
import difflib
import json
import re
from collections import defaultdict
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode
from uuid import uuid4

from . import db, github
from .service import now

_SHA = re.compile(r"[a-f0-9]{40}")


class ProposalError(RuntimeError):
    pass


def _sha(value: str) -> str:
    if not _SHA.fullmatch(value):
        raise ProposalError("GitHub did not provide a valid Git object ID")
    return value


def list_proposals(pr_id: int, project_id: int) -> list[dict]:
    return db.rows(
        "SELECT id, head_sha, patch, branch, applied_sha, rolled_back, created_at, follow_up_number "
        "FROM fix_proposals WHERE pr_id = ? AND project_id = ? ORDER BY created_at DESC, id LIMIT 20",
        (pr_id, project_id),
    )


def _snapshot(pr_id: int, project_id: int) -> dict:
    pr = db.row(
        "SELECT p.id, p.number, p.state, p.head_sha, r.full_name FROM pull_requests p "
        "JOIN repos r ON r.id = p.repo_id WHERE p.id = ? AND r.project_id = ?", (pr_id, project_id),
    )
    if not pr or pr["state"] != "open":
        raise ProposalError("The pull request is no longer open in this project")
    _sha(pr["head_sha"])
    live = github.get_pr(pr["full_name"], pr["number"])
    if live.get("state") != "open" or live["head"]["sha"] != pr["head_sha"]:
        raise ProposalError("The pull request changed. Refresh before preparing fixes")
    if (live["head"].get("repo") or {}).get("full_name", "").lower() != pr["full_name"].lower():
        raise ProposalError("Fix branches are supported for same-repository pull requests")
    return {**pr, "head_ref": live["head"].get("ref")}


def _git_object(repo: str, kind: str, sha: str) -> dict:
    return github.gh_api(f"repos/{repo}/git/{kind}/{_sha(sha)}")


def _existing_file(repo: str, tree_sha: str, path: str, trees: dict) -> tuple[str, str]:
    parts = PurePosixPath(path).parts
    if (
        not parts or "/".join(parts) != path or path.startswith("/")
        or any(part in (".", "..") or part.lower() in (".git", ".github") for part in parts)
        or any(ord(char) < 32 or char == "\\" for char in path)
    ):
        raise ProposalError("A suggestion refers to an unsupported path")
    for position, part in enumerate(parts):
        if tree_sha not in trees:
            tree = _git_object(repo, "trees", tree_sha)
            if tree.get("truncated"):
                raise ProposalError("The repository tree is too large to validate")
            trees[tree_sha] = {entry["path"]: entry for entry in tree["tree"]}
        item = trees[tree_sha].get(part)
        if not item:
            raise ProposalError("A suggested file no longer exists")
        tree_sha = _sha(item["sha"])
        if position < len(parts) - 1 and item["type"] != "tree":
            raise ProposalError("A suggestion refers to an unsupported path")
    if item["type"] != "blob" or item["mode"] not in ("100644", "100755"):
        raise ProposalError("Only ordinary text files can be changed")
    blob = _git_object(repo, "blobs", tree_sha)
    if blob.get("encoding") != "base64" or blob.get("size", 200_001) > 200_000:
        raise ProposalError("A suggested file exceeds the text size limit")
    try:
        content = base64.b64decode("".join(blob["content"].split()), validate=True).decode()
    except (UnicodeError, binascii.Error):
        raise ProposalError("A suggested file is not UTF-8 text") from None
    if "\0" in content:
        raise ProposalError("A suggested file is binary")
    return content, item["mode"]


# A suggestion replaces exactly the line the review named. Models sometimes name a line next to
# the one they mean, and replacing the wrong line can silently delete unrelated code, so refuse a
# suggestion that clearly matches a nearby line better than its own.
PLACEMENT_WINDOW = 3
PLACEMENT_MIN_MATCH = 0.8
PLACEMENT_MARGIN = 0.25


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.strip(), b.strip()).ratio()


def _check_placement(path: str, lines: list[str], line: int, suggestion: str) -> None:
    target = _similarity(lines[line - 1], suggestion)
    best_line, best = line, target
    for other in range(max(1, line - PLACEMENT_WINDOW), min(len(lines), line + PLACEMENT_WINDOW) + 1):
        text = lines[other - 1].strip()
        if other == line or len(text) < 4:  # braces and blank lines say nothing about placement
            continue
        score = _similarity(text, suggestion)
        if score > best:
            best_line, best = other, score
    if best_line != line and best >= PLACEMENT_MIN_MATCH and best - target >= PLACEMENT_MARGIN:
        raise ProposalError(
            f"The suggestion for {path}:{line} looks like it belongs on line {best_line}. "
            "Check the finding, then apply the change by hand"
        )


def prepare(pr_id: int, project_id: int, ids: list[int]) -> dict:
    pr = _snapshot(pr_id, project_id)
    repo, head = pr["full_name"], pr["head_sha"]
    findings = db.rows(
        f"SELECT path, line, suggestion FROM findings WHERE pr_id = ? AND head_sha = ? "
        f"AND status = 'pending' AND in_diff = 1 AND id IN ({','.join('?' for _ in ids)})",
        (pr_id, head, *ids),
    )
    if len(findings) != len(set(ids)):
        raise ProposalError("Select pending suggestions from the current commit")
    by_path = defaultdict(dict)
    for finding in findings:
        path, line, suggestion = finding["path"], finding["line"], finding["suggestion"]
        if not path or not line or not suggestion or len(suggestion) > 4000 or suggestion.count("\n") >= 20 or any(
            ord(char) < 32 and char not in "\t\n" for char in suggestion
        ):
            raise ProposalError("Select bounded replacements of up to 20 lines for reviewed source lines")
        if line in by_path[path] and by_path[path][line] != suggestion:
            raise ProposalError("Two suggestions propose different edits to the same line")
        by_path[path][line] = suggestion
    if len(by_path) > 8:
        raise ProposalError("Select suggestions in at most eight files")
    commit = _git_object(repo, "commits", head)
    tree_sha = _sha(commit["tree"]["sha"])
    trees, edits, diff = {}, [], []
    for path, replacements in sorted(by_path.items()):
        original, mode = _existing_file(repo, tree_sha, path, trees)
        old = original.splitlines(keepends=True)
        new = old.copy()
        for line, replacement in sorted(replacements.items(), reverse=True):
            if not 1 <= line <= len(old):
                raise ProposalError("A suggested line is outside the reviewed file")
            replacement_lines = replacement.split("\n")
            _check_placement(path, old, line, replacement_lines[0])
            suffix = "\r\n" if old[line - 1].endswith("\r\n") else "\n" if old[line - 1].endswith("\n") else ""
            newline = suffix or ("\r\n" if "\r\n" in original else "\n")
            new[line - 1:line] = [part + newline for part in replacement_lines[:-1]] + [replacement_lines[-1] + suffix]
        if new == old:
            continue
        diff.extend(difflib.unified_diff(
            [line.rstrip("\r\n") for line in old], [line.rstrip("\r\n") for line in new],
            f"a/{path}", f"b/{path}", lineterm="",
        ))
        edits.append({"path": path, "mode": mode, "type": "blob", "content": "".join(new)})
    patch = "\n".join(diff)
    if not edits or len(patch) > 80_000:
        raise ProposalError("The resulting diff is empty or exceeds the preview limit")
    proposal_id = uuid4().hex
    branch = f"pr-review-desk/fix-{proposal_id}"
    with db.tx() as conn:
        saved = conn.execute(
            "INSERT INTO fix_proposals (id, pr_id, project_id, head_sha, original_tree, patch, edits, branch, created_at) "
            "SELECT ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM pull_requests p "
            "JOIN repos r ON r.id = p.repo_id WHERE p.id = ? AND p.head_sha = ? AND r.project_id = ? AND p.state = 'open')",
            (proposal_id, pr_id, project_id, head, tree_sha, patch, json.dumps(edits), branch, now(),
             pr_id, head, project_id),
        ).rowcount
        if not saved:
            raise ProposalError("The pull request changed before saving the proposal")
    return _public(_load(pr_id, project_id, proposal_id))


def apply(pr_id: int, project_id: int, proposal_id: str, token: str | None) -> dict:
    proposal = _load(pr_id, project_id, proposal_id)
    if proposal["applied_sha"]:
        return _public(proposal)
    pr = _snapshot(pr_id, project_id)
    if pr["head_sha"] != proposal["head_sha"]:
        raise ProposalError("The proposal is for an earlier commit")
    repo = pr["full_name"]
    commit = proposal["prepared_sha"]
    if not commit:
        tree = _write(repo, "trees", {"base_tree": proposal["original_tree"], "tree": json.loads(proposal["edits"])}, token)
        commit = _sha(_write(repo, "commits", {
            "message": "Apply reviewed PR Review Desk suggestions",
            "tree": _sha(tree["sha"]), "parents": [proposal["head_sha"]],
        }, token)["sha"])
        with db.tx() as conn:
            row = conn.execute(
                "UPDATE fix_proposals SET prepared_sha = COALESCE(prepared_sha, ?) WHERE id = ? RETURNING prepared_sha",
                (commit, proposal_id),
            ).fetchone()
            commit = row["prepared_sha"]
    pr = _snapshot(pr_id, project_id)
    if pr["head_sha"] != proposal["head_sha"]:
        raise ProposalError("The pull request changed before branch creation")
    try:
        _write(repo, "refs", {"ref": f"refs/heads/{proposal['branch']}", "sha": commit}, token)
    except github.GitHubError:
        if _branch_head(repo, proposal["branch"], token) != commit:
            raise ProposalError("The fix branch already exists with different content") from None
    db.execute("UPDATE fix_proposals SET applied_sha = ? WHERE id = ?", (commit, proposal_id))
    return _public(_load(pr_id, project_id, proposal_id))


def open_follow_up(pr_id: int, project_id: int, proposal_id: str, token: str | None) -> dict:
    proposal = _load(pr_id, project_id, proposal_id)
    if proposal["follow_up_number"]:
        return _public(proposal)
    if not proposal["applied_sha"] or proposal["rolled_back"]:
        raise ProposalError("Apply the fix proposal before opening a follow-up pull request")
    pr = _snapshot(pr_id, project_id)
    repo, base = pr["full_name"], pr["head_ref"]
    branch = proposal["branch"]
    if not base or base == branch or pr["head_sha"] != proposal["head_sha"]:
        raise ProposalError("The original pull request has changed")
    if _branch_head(repo, branch, token) != proposal["applied_sha"]:
        raise ProposalError("The approved fix branch has changed")
    if _branch_head(repo, base, token) != proposal["head_sha"]:
        raise ProposalError("The original pull request branch has changed")

    endpoint = f"repos/{repo}/pulls"
    try:
        created = github.gh_api(endpoint, method="POST", token=token, payload={
            "title": f"Apply approved fixes for #{pr['number']}",
            "body": f"Applies the approved PR Review Desk fixes to #{pr['number']}.",
            "head": branch, "base": base, "draft": True,
        })
        number = created["number"]
    except github.GitHubError:
        query = urlencode({"head": f"{repo.split('/')[0]}:{branch}", "base": base, "state": "all"})
        candidates = github.gh_api(f"{endpoint}?{query}", token=token)
        existing = next((item for item in candidates
                         if item["head"]["sha"] == proposal["applied_sha"]
                         and item["head"]["ref"] == branch and item["base"]["ref"] == base), None)
        if existing is None:
            raise
        number = existing["number"]
    if type(number) is not int or number < 1:
        raise ProposalError("GitHub did not provide a valid follow-up pull request number")
    db.execute("UPDATE fix_proposals SET follow_up_number = ? WHERE id = ?", (number, proposal_id))
    return _public(_load(pr_id, project_id, proposal_id))


def rollback(pr_id: int, project_id: int, proposal_id: str, token: str | None) -> dict:
    proposal = _load(pr_id, project_id, proposal_id)
    if proposal["rolled_back"]:
        return _public(proposal)
    if not proposal["applied_sha"]:
        raise ProposalError("The fix branch has not been created")
    repo = proposal["full_name"]
    head = _branch_head(repo, proposal["branch"], token)
    if proposal["rollback_sha"] and head == proposal["rollback_sha"]:
        db.execute("UPDATE fix_proposals SET rolled_back = 1 WHERE id = ?", (proposal_id,))
        return _public(_load(pr_id, project_id, proposal_id))
    if head != proposal["applied_sha"]:
        raise ProposalError("The fix branch has changed. Revert it manually")
    commit = proposal["rollback_sha"] or _sha(_write(repo, "commits", {
        "message": "Revert PR Review Desk fix proposal", "tree": proposal["original_tree"], "parents": [head],
    }, token)["sha"])
    with db.tx() as conn:
        row = conn.execute(
            "UPDATE fix_proposals SET rollback_sha = COALESCE(rollback_sha, ?) WHERE id = ? RETURNING rollback_sha",
            (commit, proposal_id),
        ).fetchone()
        commit = row["rollback_sha"]
    github.gh_api(
        f"repos/{repo}/git/refs/heads/{quote(proposal['branch'], safe='/')}", method="PATCH",
        payload={"sha": commit, "force": False}, token=token,
    )
    db.execute("UPDATE fix_proposals SET rolled_back = 1 WHERE id = ?", (proposal_id,))
    return _public(_load(pr_id, project_id, proposal_id))


def _load(pr_id: int, project_id: int, proposal_id: str) -> dict:
    row = db.row(
        "SELECT f.*, r.full_name FROM fix_proposals f JOIN pull_requests p ON p.id = f.pr_id "
        "JOIN repos r ON r.id = p.repo_id WHERE f.id = ? AND f.pr_id = ? AND f.project_id = ? "
        "AND r.project_id = ?", (proposal_id, pr_id, project_id, project_id),
    )
    if not row:
        raise ProposalError("Fix proposal not found in this project")
    return row


def _public(proposal: dict) -> dict:
    return {key: proposal[key] for key in ("id", "head_sha", "patch", "branch", "applied_sha", "rolled_back", "created_at", "follow_up_number")}


def _write(repo: str, kind: str, payload: dict, token: str | None) -> dict:
    return github.gh_api(f"repos/{repo}/git/{kind}", method="POST", payload=payload, token=token)


def _branch_head(repo: str, branch: str, token: str | None) -> str:
    return _sha(github.gh_api(f"repos/{repo}/git/ref/heads/{quote(branch, safe='/')}", token=token)["object"]["sha"])
