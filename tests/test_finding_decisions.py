"""Decision retries must never turn one human approval into multiple GitHub comments."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

import pytest

from app import db, github
from app.service import DecisionError, Poster, Service, accept_finding, decline_finding
from conftest import HEADERS, make_pr, make_project

URL = "https://github.com/acme/app/pull/1#discussion_r1"


@pytest.fixture
def pending_finding():
    return make_pr(make_project("Team"))


def test_repeated_decisions_are_idempotent(client, monkeypatch, pending_finding):
    post = Mock(return_value=URL)
    monkeypatch.setattr(github, "post_inline_comment", post)
    endpoint = f"/api/findings/{pending_finding['finding_id']}"
    first = client.post(f"{endpoint}/accept", json={"body": "Approved text"}, headers=HEADERS)
    retry = client.post(f"{endpoint}/accept", json={"body": "Another text"}, headers=HEADERS)
    assert first.status_code == retry.status_code == 200
    assert first.json() == retry.json()
    assert retry.json()["posted_body"] == "Approved text"
    assert len(db.rows("SELECT id FROM audit_log WHERE action = 'finding.post'")) == 1
    assert client.post(f"{endpoint}/decline", headers=HEADERS).status_code == 409
    post.assert_called_once()

    second = make_pr(make_project("Other"), repo="acme/other")
    endpoint = f"/api/findings/{second['finding_id']}"
    first = client.post(f"{endpoint}/decline", headers=HEADERS)
    retry = client.post(f"{endpoint}/decline", headers=HEADERS)
    assert first.status_code == retry.status_code == 200
    assert first.json() == retry.json()
    assert len(db.rows("SELECT id FROM audit_log WHERE action = 'finding.decline'")) == 1
    assert client.post(f"{endpoint}/accept", json={}, headers=HEADERS).status_code == 409


def test_concurrent_accept_and_decline_respect_committed_claim(monkeypatch, pending_finding):
    started, release = Event(), Event()

    def post(*args, **kwargs):
        started.set()
        if not release.wait(5):
            pytest.fail("Timed out waiting for the concurrent request")
        return URL

    send = Mock(side_effect=post)
    monkeypatch.setattr(github, "post_inline_comment", send)
    monkeypatch.setattr(github, "find_posted_comment", Mock(return_value=None))
    finding_id = pending_finding["finding_id"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        winner = executor.submit(accept_finding, finding_id, None)
        try:
            assert started.wait(5)
            with pytest.raises(DecisionError, match="in progress"):
                executor.submit(accept_finding, finding_id, None).result(timeout=5)
            with pytest.raises(DecisionError, match="in progress"):
                executor.submit(decline_finding, finding_id).result(timeout=5)
        finally:
            release.set()
        assert winner.result(timeout=5)[0]["status"] == "posted"
    send.assert_called_once()


def test_lost_response_is_reconciled_without_fallback_or_resend(monkeypatch, pending_finding):
    inline = Mock(side_effect=github.GitHubError("Timed out"))
    general = Mock()
    monkeypatch.setattr(github, "post_inline_comment", inline)
    monkeypatch.setattr(github, "post_general_comment", general)
    finding_id = pending_finding["finding_id"]
    with pytest.raises(DecisionError, match="did not confirm"):
        accept_finding(finding_id, "Original text", Poster(login="original", decided_by="reviewer"))

    post = db.row("SELECT * FROM finding_posts WHERE finding_id = ?", (finding_id,))
    assert inline.call_args.args[-1].endswith(post["marker"])
    assert "token" not in post
    db.init()  # Simulate reopening the database after application restart.
    find = Mock(side_effect=[None, URL])
    monkeypatch.setattr(github, "find_posted_comment", find)

    with pytest.raises(DecisionError, match="outcome"):
        accept_finding(finding_id, "Retry")
    finding, changed = accept_finding(finding_id, "Retry")
    assert changed and finding["status"] == "posted"
    assert (finding["posted_body"], finding["posted_as"], finding["decided_by"]) == (
        "Original text", "original", "reviewer"
    )
    assert find.call_args.args == ("acme/app", 1, post["marker"], "original", None)
    assert db.row("SELECT * FROM finding_posts WHERE finding_id = ?", (finding_id,)) is None
    inline.assert_called_once()
    general.assert_not_called()


def test_explicit_rejection_unlocks_retry_and_inline_422_can_fall_back(monkeypatch, pending_finding):
    inline = Mock(side_effect=[github.GitHubRejected("Forbidden", 403), github.GitHubRejected("Invalid line", 422)])
    general = Mock(return_value=URL)
    monkeypatch.setattr(github, "post_inline_comment", inline)
    monkeypatch.setattr(github, "post_general_comment", general)
    finding_id = pending_finding["finding_id"]
    with pytest.raises(DecisionError, match="rejected"):
        accept_finding(finding_id, None)
    general.assert_not_called()
    assert db.row("SELECT * FROM finding_posts WHERE finding_id = ?", (finding_id,)) is None
    finding, changed = accept_finding(finding_id, "Try again")
    assert changed and finding["status"] == "posted"
    general.assert_called_once()


def test_new_review_preserves_a_finding_with_an_unconfirmed_post(monkeypatch, pending_finding):
    monkeypatch.setattr(github, "post_inline_comment", Mock(side_effect=github.GitHubError("Timed out")))
    with pytest.raises(DecisionError):
        accept_finding(pending_finding["finding_id"], None)
    pr_id = pending_finding["pr_id"]
    review = db.row("SELECT id FROM reviews WHERE pr_id = ?", (pr_id,))
    Service()._store_findings(pr_id, review["id"], "new-sha", [], {})
    assert db.row("SELECT status FROM findings WHERE id = ?", (pending_finding["finding_id"],))["status"] == "pending"


def test_comment_lookup_checks_all_pages_and_original_author(monkeypatch):
    marker = "<!-- pr-review-desk:example -->"
    call = Mock(return_value=(
        f'[[{{"body": "{marker}", "user": {{"login": "other"}}, "html_url": "wrong"}}],'
        f'[{{"body": "Approved text\\n{marker}", "user": {{"login": "REVIEWER"}}, "html_url": "{URL}"}}]]'
    ))
    monkeypatch.setattr(github, "gh", call)

    assert github.find_posted_comment("acme/app", 1, marker, "reviewer", "personal-token") == URL
    call.assert_called_once_with(
        "api", "--paginate", "--slurp", "repos/acme/app/pulls/1/comments?per_page=100",
        token="personal-token",
    )


def test_stale_finding_cannot_create_a_new_comment(monkeypatch, pending_finding):
    post = Mock()
    monkeypatch.setattr(github, "post_inline_comment", post)
    db.execute("UPDATE pull_requests SET head_sha = 'other' WHERE id = ?", (pending_finding["pr_id"],))

    with pytest.raises(DecisionError, match="earlier pull request commit"):
        accept_finding(pending_finding["finding_id"], None)

    post.assert_not_called()
