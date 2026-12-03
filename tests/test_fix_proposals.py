import json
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
        "state": "open", "head": {"sha": HEAD, "ref": "feature", "repo": {"full_name": "acme/app"}},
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
        if path.endswith("/git/ref/heads/feature"):
            return {"object": {"sha": HEAD}}
        if path.endswith("/pulls") and method == "POST":
            assert payload["head"].startswith("pr-review-desk/fix-")
            assert payload["base"] == "feature"
            assert payload["draft"] is True
            return {"number": 22}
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
    follow_up = f"{base}/{proposal['id']}/follow-up"
    assert client.post(follow_up, headers=HEADERS, json={"confirmed": False}).status_code == 422
    branch_head = REVERT
    assert client.post(follow_up, headers=HEADERS, json={"confirmed": True}).status_code == 409
    branch_head = NEW_COMMIT
    for _ in range(2):
        response = client.post(follow_up, headers=HEADERS, json={"confirmed": True})
        assert response.status_code == 200, response.text
        assert response.json()["follow_up_number"] == 22
    assert sum(path.endswith("/pulls") for _, path, _ in writes) == 1
    assert client.get(base).json()[0]["follow_up_number"] == 22
    rollback = client.post(f"{base}/{proposal['id']}/rollback", headers=HEADERS, json={"confirmed": True})
    assert rollback.json()["rolled_back"] == 1
    assert writes[-1][0] == "PATCH" and writes[-1][2] == {"sha": REVERT, "force": False}
    assert branch_head == REVERT


def _prepare_with_file(client, monkeypatch, content: str, line: int, suggestion: str):
    """Prepare a proposal for one suggestion against a file with the given content."""
    import base64

    monkeypatch.setattr(config, "FIX_PROPOSALS_ENABLED", True)
    pr = make_pr(make_project("Team"))
    db.execute("UPDATE pull_requests SET head_sha = ? WHERE id = ?", (HEAD, pr["pr_id"]))
    db.execute("UPDATE findings SET head_sha = ?, path = 'app.properties', line = ?, suggestion = ? WHERE id = ?",
               (HEAD, line, suggestion, pr["finding_id"]))
    monkeypatch.setattr(github, "get_pr", Mock(return_value={
        "state": "open", "head": {"sha": HEAD, "repo": {"full_name": "acme/app"}},
    }))
    encoded = base64.b64encode(content.encode()).decode()

    def gh(path, *, method="GET", payload=None, token=None):
        assert method == "GET", "preparing a proposal must not write to GitHub"
        if path.endswith(f"/commits/{HEAD}"):
            return {"tree": {"sha": TREE}}
        if path.endswith(f"/trees/{TREE}"):
            return {"tree": [{"path": "app.properties", "mode": "100644", "type": "blob", "sha": BLOB}]}
        if path.endswith(f"/blobs/{BLOB}"):
            return {"encoding": "base64", "size": len(content), "content": encoded}
        raise AssertionError(path)

    monkeypatch.setattr(github, "gh_api", gh)
    return client.post(f"/api/prs/{pr['pr_id']}/fix-proposals", headers=HEADERS,
                       json={"finding_ids": [pr["finding_id"]]})


CONFIG = """debezium.transforms.addkey.value.literal=${SYNC_KEY}
debezium.sink.http.headers.prefix=x-
debezium.sink.http.headers.encode.base64=false
debezium.sink.http.retries=5
debezium.sink.http.retry.interval.ms=2000
"""


def test_refuses_a_suggestion_that_belongs_on_a_nearby_line(client, monkeypatch):
    # Seen in a real review: the finding named line 3, but the suggestion rewrites line 4.
    # Applying it would delete the base64 setting and leave a duplicate retries line.
    response = _prepare_with_file(client, monkeypatch, CONFIG, 3, "debezium.sink.http.retries=30")
    assert response.status_code == 409
    assert "belongs on line 4" in response.json()["detail"]


def test_accepts_a_suggestion_on_the_right_line(client, monkeypatch):
    response = _prepare_with_file(client, monkeypatch, CONFIG, 4, "debezium.sink.http.retries=30")
    assert response.status_code == 200, response.text
    patch = response.json()["patch"]
    assert "-debezium.sink.http.retries=5" in patch and "+debezium.sink.http.retries=30" in patch
    assert "encode.base64" not in [line[1:] for line in patch.splitlines() if line.startswith(("+", "-"))]


def test_accepts_a_rewrite_that_resembles_no_nearby_line(client, monkeypatch):
    code = "items = load()\nfirst = items[0]\nprint(first)\n"
    response = _prepare_with_file(client, monkeypatch, code, 2, "first = items[0] if items else None")
    assert response.status_code == 200, response.text


def test_braces_on_nearby_lines_do_not_count(client, monkeypatch):
    code = "if x:\n    return y\n}\n"
    response = _prepare_with_file(client, monkeypatch, code, 2, "}")
    assert response.status_code == 200, response.text


def test_previews_a_multiline_replacement_without_changing_other_lines(client, monkeypatch):
    response = _prepare_with_file(client, monkeypatch, "first\r\nold\r\nlast", 2, "new\nmore")
    assert response.status_code == 200, response.text
    assert "-old\n+new\n+more\n last" in response.json()["patch"]
    edits = db.row("SELECT edits FROM fix_proposals WHERE id = ?", (response.json()["id"],))["edits"]
    assert json.loads(edits)[0]["content"] == "first\r\nnew\r\nmore\r\nlast"
