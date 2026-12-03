from unittest.mock import Mock

from app import config, db, github
from tests.conftest import HEADERS, make_pr, make_project

HEAD = "a" * 40
TREE = "b" * 40
BLOB = "c" * 40
NEW_TREE = "d" * 40
NEW_COMMIT = "e" * 40
REVERT = "f" * 40


def test_fix_proposals_require_approval_and_use_a_separate_branch(client, monkeypatch):
    monkeypatch.setattr(config, "FIX_PROPOSALS_ENABLED", True)
    pr = make_pr(make_project("Team"))
    db.execute("UPDATE pull_requests SET head_sha = ? WHERE id = ?", (HEAD, pr["pr_id"]))
    db.execute("UPDATE findings SET head_sha = ?, line = 1, suggestion = 'new line' WHERE id = ?",
               (HEAD, pr["finding_id"]))
    second = db.execute(
        "INSERT INTO findings (pr_id, review_id, head_sha, severity, path, line, title, body, suggestion, "
        "in_diff, fingerprint, created_at) SELECT pr_id, review_id, head_sha, severity, 'b.py', line, title, body, "
        "'second line', in_diff, 'second', created_at FROM findings WHERE id = ?",
        (pr["finding_id"],),
    )
    monkeypatch.setattr(github, "get_pr", Mock(return_value={
        "state": "open", "head": {"sha": HEAD, "repo": {"full_name": "acme/app"}},
    }))
    writes = []
    branch_head = None

    def gh(path, *, method="GET", payload=None, token=None):
        nonlocal branch_head
        if method != "GET":
            writes.append((method, path, payload))
        if path.endswith(f"/commits/{HEAD}"):
            return {"tree": {"sha": TREE}}
        if path.endswith(f"/trees/{TREE}"):
            return {"tree": [{"path": name, "mode": "100644", "type": "blob", "sha": BLOB}
                             for name in ("a.py", "b.py")]}
        if path.endswith(f"/blobs/{BLOB}"):
            return {"encoding": "base64", "size": 9, "content": "b2xkIGxpbmUK"}
        if path.endswith("/trees"):
            assert [row["path"] for row in payload["tree"]] == ["a.py", "b.py"]
            return {"sha": NEW_TREE}
        if path.endswith("/commits"):
            return {"sha": NEW_COMMIT if payload["tree"] == NEW_TREE else REVERT}
        if path.endswith("/refs") or method == "PATCH":
            branch_head = payload["sha"]
            return {"object": {"sha": branch_head}}
        if "/git/ref/heads/" in path:
            return {"object": {"sha": branch_head}}
        raise AssertionError(path)

    monkeypatch.setattr(github, "gh_api", gh)
    base = f"/api/prs/{pr['pr_id']}/fix-proposals"
    response = client.post(base, headers=HEADERS, json={"finding_ids": [pr["finding_id"], second]})
    assert response.status_code == 200, response.text
    proposal = response.json()
    assert "+new line" in proposal["patch"] and "+second line" in proposal["patch"]
    assert not writes
    apply = f"{base}/{proposal['id']}/apply"
    assert client.post(apply, headers=HEADERS, json={"confirmed": False}).status_code == 422
    assert writes == []
    for _ in range(2):
        assert client.post(apply, headers=HEADERS, json={"confirmed": True}).json()["applied_sha"] == NEW_COMMIT
    assert sum(path.endswith("/refs") for _, path, _ in writes) == 1
    assert branch_head == NEW_COMMIT
    rollback = client.post(f"{base}/{proposal['id']}/rollback", headers=HEADERS, json={"confirmed": True})
    assert rollback.json()["rolled_back"] == 1
    assert writes[-1][0] == "PATCH" and writes[-1][2] == {"sha": REVERT, "force": False}
    assert branch_head == REVERT
