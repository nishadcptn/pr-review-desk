from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import time
from unittest.mock import Mock

from app import config, db, github
from app.service import RETRY_LIMIT, Service, now
from tests.conftest import make_pr, make_project


def test_restart_preserves_live_leases_and_requeues_expired_work():
    project = make_project("Queue")
    expired = make_pr(project, number=1)["pr_id"]
    live = make_pr(project, number=2)["pr_id"]
    for pr, until in ((expired, int(time()) - 5), (live, int(time()) + 60)):
        db.execute("UPDATE pull_requests SET review_status = 'reviewing' WHERE id = ?", (pr,))
        db.execute(
            "INSERT INTO reviews (pr_id, head_sha, status, started_at, lease_owner, lease_until) "
            "VALUES (?, 'abc123', 'running', ?, 'other-process', ?)", (pr, now(), until),
        )
    Service()._recover_expired_reviews()
    assert db.row("SELECT review_status, review_retries FROM pull_requests WHERE id = ?", (expired,)) == {
        "review_status": "queued", "review_retries": 1,
    }
    assert db.row("SELECT status FROM reviews WHERE pr_id = ? ORDER BY id DESC", (expired,))["status"] == "failed"
    assert db.row("SELECT review_status FROM pull_requests WHERE id = ?", (live,))["review_status"] == "reviewing"

    db.execute("UPDATE pull_requests SET review_status = 'reviewing', review_retries = ? WHERE id = ?",
               (RETRY_LIMIT, expired))
    Service()._recover_expired_reviews()
    assert db.row("SELECT review_status FROM pull_requests WHERE id = ?", (expired,))["review_status"] == "failed"


def test_sqlite_claim_prevents_duplicate_execution_and_caps_workers(monkeypatch):
    monkeypatch.setattr(config, "REVIEW_WORKERS", 1)
    project = make_project("Queue")
    first, second = (make_pr(project, number=n)["pr_id"] for n in (1, 2))
    worker = Service()
    for pr in (first, second):
        worker.request_review(pr)
    started, release = Event(), Event()

    def read_snapshot(*args):
        started.set()
        assert release.wait(5)
        return {"state": "closed"}

    snapshot = Mock(side_effect=read_snapshot)
    monkeypatch.setattr(github, "get_pr", snapshot)
    with ThreadPoolExecutor(max_workers=2) as pool:
        running = pool.submit(worker.review_pr, first)
        try:
            assert started.wait(5)
            other_worker = Service()
            assert other_worker.review_pr(first) is False
            assert other_worker.review_pr(second) is False
            snapshot.assert_called_once()
            assert db.row("SELECT review_status FROM pull_requests WHERE id = ?", (second,))["review_status"] == "queued"
        finally:
            release.set()
        assert running.result(timeout=5) is False


def test_expired_worker_cannot_overwrite_replacement_status(monkeypatch):
    project = make_project("Queue")
    pr = make_pr(project)["pr_id"]
    worker = Service()
    worker.request_review(pr)

    def expire(*args):
        db.execute("UPDATE reviews SET lease_until = 0 WHERE pr_id = ? AND status = 'running'", (pr,))
        Service()._recover_expired_reviews()
        return {"state": "closed"}

    monkeypatch.setattr(github, "get_pr", expire)
    assert worker.review_pr(pr) is False
    assert db.row("SELECT state, review_status FROM pull_requests WHERE id = ?", (pr,)) == {
        "state": "open", "review_status": "queued",
    }
