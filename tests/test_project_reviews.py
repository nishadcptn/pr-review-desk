"""Project review policies at the polling and review service boundaries."""

import json
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from app import db, github, reviewer
from app.service import Service
from tests.conftest import make_pr, make_project


@pytest.mark.parametrize(
    "global_drafts, project_drafts, auto_review, queued",
    [
        (False, None, True, [1]),
        (True, None, True, [1, 2]),
        (True, False, True, [1]),
        (False, True, True, [1, 2]),
        (True, True, False, []),
    ],
)
@pytest.mark.parametrize("existing", [False, True], ids=["discovery", "new-commit"])
def test_poll_applies_project_review_policy(
    monkeypatch, global_drafts, project_drafts, auto_review, queued, existing
):
    db.update_settings({"review_drafts": global_drafts})
    project_id = make_project("Team", review_drafts=project_drafts, auto_review=int(auto_review))
    repo = "acme/active"
    if existing:
        make_pr(project_id, repo, 1)
        make_pr(project_id, repo, 2)
    else:
        db.execute(
            "INSERT INTO repos (full_name, project_id, added_at, review_existing) VALUES (?, ?, ?, 1)",
            (repo, project_id, "2025-01-01"),
        )
    make_pr(make_project("Paused", paused=1), "acme/paused")
    disabled = make_pr(project_id, "acme/disabled")
    db.execute("UPDATE repos SET enabled = 0 WHERE id = ?", (disabled["repo_id"],))

    prs = [
        {
            "number": number, "title": "Fix things", "draft": draft,
            "html_url": f"https://github.com/{repo}/pull/{number}",
            "base": {"ref": "main"}, "head": {"ref": "change", "sha": "new-head"},
            "created_at": "2025-01-01", "updated_at": "2025-01-02",
        }
        for number, draft in [(1, False), (2, True)]
    ]
    list_open = Mock(return_value=prs)
    monkeypatch.setattr(github, "list_open_prs", list_open)
    monkeypatch.setattr(github, "fetch_pr_activity", Mock(return_value={}))

    ids = Service().poll_all()

    list_open.assert_called_once_with(repo)
    rows = db.rows(
        "SELECT p.id, p.number, p.head_sha, p.review_status FROM pull_requests p "
        "JOIN repos r ON r.id = p.repo_id WHERE r.full_name = ? ORDER BY p.number", (repo,),
    )
    inactive_status = "done" if existing else "skipped"
    assert [(p["number"], p["head_sha"], p["review_status"]) for p in rows] == [
        (number, "new-head", "queued" if number in queued else inactive_status) for number in [1, 2]
    ]
    assert ids == [p["id"] for p in rows if p["number"] in queued]


@pytest.mark.parametrize(
    "project_model, project_effort, expected_model, expected_effort",
    [
        ("project-model", None, "project-model", "high"),
        (None, "low", "global-model", "low"),
        ("", "", "", ""),
    ],
)
def test_review_resolves_project_overrides_and_records_auth_mode(
    monkeypatch, tmp_path, project_model, project_effort, expected_model, expected_effort
):
    db.update_settings({"model": "global-model", "effort": "high"})
    pr_id = make_pr(make_project("Team", model=project_model, effort=project_effort))["pr_id"]
    db.execute("UPDATE pull_requests SET review_status = 'queued' WHERE id = ?", (pr_id,))
    head_sha = "a" * 40
    db.execute("UPDATE pull_requests SET head_sha = ? WHERE id = ?", (head_sha, pr_id))
    monkeypatch.setattr(github, "get_pr", Mock(return_value={
        "state": "open", "number": 1, "title": "Fix things",
        "head": {"ref": "change", "sha": head_sha}, "base": {"ref": "main", "sha": "b" * 40},
    }))
    monkeypatch.setattr(github, "pr_worktree", Mock(return_value=nullcontext((tmp_path, head_sha))))
    monkeypatch.setattr(github, "local_diff", Mock(return_value=""))
    monkeypatch.setattr(github, "changed_files", Mock(return_value=["app/auth.py"]))
    check = {
        "category": "Functional",
        "scenario": "Sign in with a valid invitation",
        "setup": "Create a test invitation.",
        "steps": ["Open the invitation link.", "Sign in with the invited account."],
        "expected": "The invited account can open its project.",
        "paths": ["app/auth.py"],
    }
    run = Mock(return_value={
        "summary": "Looks good", "findings": [], "cost_usd": 0.01, "duration_ms": 42, "claude_auth": "api_key",
        "qa_plan": [check],
    })
    monkeypatch.setattr(reviewer, "run_review", run)

    Service().review_pr(pr_id)

    run.assert_called_once()
    assert json.loads(db.row("SELECT qa_plan FROM reviews WHERE pr_id = ? ORDER BY id DESC LIMIT 1", (pr_id,))["qa_plan"]) == [check]
    assert run.call_args.args[0] == tmp_path
    assert run.call_args.kwargs == {"model": expected_model, "effort": expected_effort}
    assert db.row("SELECT status, claude_auth FROM reviews WHERE pr_id = ? ORDER BY id DESC LIMIT 1", (pr_id,)) == {
        "status": "done", "claude_auth": "api_key",
    }


@pytest.mark.parametrize("count", [0, 1, 100, 101, 200, 201])
def test_open_pr_pagination(monkeypatch, count):
    prs = [{"number": n} for n in range(1, count + 1)]
    pages = [prs[i:i + 100] for i in range(0, count, 100)]
    if count % 100 == 0:
        pages.append([])
    api = Mock(side_effect=pages)
    monkeypatch.setattr(github, "gh_api", api)

    assert github.list_open_prs("acme/app") == prs
    assert api.call_count == len(pages)
    for page, call in enumerate(api.call_args_list, 1):
        assert call.args[0].endswith(f"&page={page}")


def test_partial_listing_does_not_close_existing_pr(monkeypatch):
    project_id = make_project("Team")
    pr = make_pr(project_id, "acme/app", 101)
    api = Mock(side_effect=[
        [{"number": n} for n in range(1, 101)],
        github.GitHubError("second page failed"),
    ])
    monkeypatch.setattr(github, "gh_api", api)

    assert Service().poll_all() == []
    assert db.row("SELECT state FROM pull_requests WHERE id = ?", (pr["pr_id"],))["state"] == "open"
    assert db.row("SELECT last_error FROM repos WHERE id = ?", (pr["repo_id"],))["last_error"] == "second page failed"


def test_open_pr_pagination_rejects_invalid_response(monkeypatch):
    monkeypatch.setattr(github, "gh_api", Mock(return_value={"message": "unexpected"}))
    with pytest.raises(github.GitHubError):
        github.list_open_prs("acme/app")


@pytest.mark.parametrize(
    "activity, expected",
    [
        ({101: {"state": "OPEN"}}, "open"),
        ({101: {"state": "CLOSED"}}, "closed"),
        ({101: {"state": "MERGED", "merged": True}}, "closed"),
        ({101: {}}, "open"),
        ({101: {"state": None}}, "open"),
        ({101: {"state": "UNKNOWN"}}, "open"),
        ({}, "open"),
    ],
)
def test_missing_pr_requires_remote_confirmation(monkeypatch, activity, expected):
    pr = make_pr(make_project("Team"), "acme/app", 101)
    monkeypatch.setattr(github, "list_open_prs", Mock(return_value=[]))
    monkeypatch.setattr(github, "fetch_pr_activity", Mock(return_value=activity))

    Service().poll_all()

    assert db.row("SELECT state FROM pull_requests WHERE id = ?", (pr["pr_id"],))["state"] == expected


def test_open_pr_pagination_deduplicates_shifted_results(monkeypatch):
    first_page = [{"number": n} for n in range(1, 101)]
    second_page = [{"number": 100, "title": "Updated"}, {"number": 101}]
    monkeypatch.setattr(github, "gh_api", Mock(side_effect=[first_page, second_page]))

    assert github.list_open_prs("acme/app") == first_page[:-1] + second_page


@pytest.mark.parametrize("remote_state", [{}, {"state": None}, {"state": "unknown"}])
def test_review_keeps_pr_open_when_github_state_is_unknown(monkeypatch, remote_state):
    pr = make_pr(make_project("Team"), "acme/app", 101)
    db.execute("UPDATE pull_requests SET review_status = 'queued' WHERE id = ?", (pr["pr_id"],))
    monkeypatch.setattr(github, "get_pr", Mock(return_value=remote_state))

    Service().review_pr(pr["pr_id"])

    row = db.row("SELECT state, review_status FROM pull_requests WHERE id = ?", (pr["pr_id"],))
    assert row == {"state": "open", "review_status": "failed"}


@pytest.mark.parametrize("change", ["before_checkout", "during_review", "local_poll", "base"])
def test_review_requeues_superseded_snapshot(monkeypatch, tmp_path, change):
    head, new_head, base = "a" * 40, "b" * 40, "c" * 40
    pr_id = make_pr(make_project("Team"))["pr_id"]
    db.execute("UPDATE pull_requests SET head_sha = ?, review_status = 'queued' WHERE id = ?", (head, pr_id))
    initial = {"state": "open", "head": {"sha": head}, "base": {"ref": "main", "sha": base}}
    latest = {"state": "open", "head": {"sha": new_head}, "base": initial["base"]}
    if change == "base":
        latest = {**initial, "base": {"ref": "main", "sha": "d" * 40}}
    if change == "local_poll":
        latest = initial

    monkeypatch.setattr(github, "get_pr", Mock(side_effect=[initial, latest]))
    fetched_head = new_head if change == "before_checkout" else head
    monkeypatch.setattr(github, "pr_worktree", Mock(return_value=nullcontext((tmp_path, fetched_head))))
    diff = Mock(return_value="")
    monkeypatch.setattr(github, "local_diff", diff)
    monkeypatch.setattr(github, "changed_files", Mock(return_value=[]))
    monkeypatch.setattr(reviewer, "build_prompt", Mock())

    def review(*args, **kwargs):
        if change == "local_poll":
            db.execute("UPDATE pull_requests SET head_sha = ? WHERE id = ?", (new_head, pr_id))
        return {"findings": [], "summary": "", "cost_usd": None, "duration_ms": None, "claude_auth": None}

    run = Mock(side_effect=review)
    monkeypatch.setattr(reviewer, "run_review", run)

    assert Service().review_pr(pr_id) is True
    assert db.row("SELECT status, head_sha FROM reviews ORDER BY id DESC LIMIT 1") == {
        "status": "failed", "head_sha": head,
    }
    pr = db.row("SELECT review_status, head_sha FROM pull_requests WHERE id = ?", (pr_id,))
    assert pr == {"review_status": "queued", "head_sha": head if change == "base" else new_head}
    if change == "before_checkout":
        run.assert_not_called()
    else:
        diff.assert_called_once_with(tmp_path, base, head)
