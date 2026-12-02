from unittest.mock import Mock

from app import config, db, github, review_providers, reviewer
from tests.conftest import HEADERS, add_member, make_pr, make_project, make_user, sign_in


def prepare_chat(monkeypatch):
    monkeypatch.setattr(config, "PR_CHAT_ENABLED", True)
    snapshot = {"head": {"sha": "abc123"}, "base": {"sha": "base"}}
    monkeypatch.setattr(github, "get_pr", Mock(return_value=snapshot))
    monkeypatch.setattr(github, "gh_api", Mock(return_value=[{"filename": "a.py", "patch": "+return 1"}]))
    provider = Mock()
    provider.answer.return_value = "The function now returns 1."
    monkeypatch.setattr(review_providers, "get_provider", Mock(return_value=provider))
    return provider


def test_chat_uses_bounded_snapshot_and_private_history(client, auth_on, monkeypatch):
    provider = prepare_chat(monkeypatch)
    project = make_project("Team")
    pr = make_pr(project)["pr_id"]
    alice = make_user("alice@example.com")
    bob = make_user("bob@example.com")
    for account in (alice, bob):
        add_member(account, project, "reviewer")
    path = f"/api/prs/{pr}/chat"
    sign_in(client, alice)
    first = client.post(path, headers=HEADERS, json={"question": "What changed?"})
    assert first.status_code == 200 and first.json()["head_sha"] == "abc123"
    assert "+return 1" in provider.answer.call_args.args[0]
    assert client.get(path).json() == [first.json()]

    sign_in(client, bob)
    assert client.get(path).json() == []
    second = client.post(path, headers=HEADERS, json={"question": "Any tests?"})
    assert second.status_code == 200
    assert "What changed?" not in provider.answer.call_args.args[0]
    db.execute("DELETE FROM users WHERE id = ?", (alice,))
    assert db.rows("SELECT user_id FROM pr_chat_turns") == [{"user_id": bob}]


def test_chat_denies_viewer_and_refuses_stale_head(client, auth_on, monkeypatch):
    provider = prepare_chat(monkeypatch)
    project = make_project("Team")
    pr = make_pr(project)["pr_id"]
    viewer = make_user("viewer@example.com")
    add_member(viewer, project, "viewer")
    sign_in(client, viewer)
    path = f"/api/prs/{pr}/chat"
    assert client.post(path, headers=HEADERS, json={"question": "What changed?"}).status_code == 403
    reviewer_id = make_user("reviewer@example.com")
    add_member(reviewer_id, project, "reviewer")
    sign_in(client, reviewer_id)
    monkeypatch.setattr(github, "get_pr", Mock(return_value={"head": {"sha": "new"}}))
    assert client.post(path, headers=HEADERS, json={"question": "What changed?"}).status_code == 409
    provider.answer.assert_not_called()


def test_claude_chat_disables_all_tools(monkeypatch, tmp_path):
    run = Mock(return_value=Mock(
        stdout='{"structured_output":{"answer":"Explanation"}}', returncode=0,
    ))
    monkeypatch.setattr(reviewer.subprocess, "run", run)
    monkeypatch.setattr(config, "CLAUDE_AUTH", "login")
    assert reviewer.run_answer(tmp_path, "Question", "") == "Explanation"
    command = run.call_args.args[0]
    assert command[command.index("--tools") + 1] == ""
    assert "--restricted" in command and "--no-session-persistence" in command
