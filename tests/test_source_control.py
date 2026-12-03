from unittest.mock import Mock

import pytest

from app import config, db, github, review_http, review_providers, source_control
from app.service import Service
from tests.conftest import HEADERS, make_project

HEAD = "a" * 40
BASE = "b" * 40
STAMP = "2026-12-01T12:00:00Z"
PATCH = "@@ -1 +1 @@\n-old\n+new"


def gitlab_mr(state="opened"):
    return {
        "iid": 3, "state": state, "title": "Test MR", "author": {"username": "contributor"},
        "created_at": STAMP, "updated_at": STAMP, "source_branch": "fix", "target_branch": "main",
        "sha": HEAD, "diff_refs": {"head_sha": HEAD, "start_sha": BASE},
    }


def bitbucket_pr(state="OPEN"):
    return {
        "id": 4, "state": state, "title": "Test PR", "author": {"nickname": "contributor"},
        "created_on": STAMP, "updated_on": STAMP,
        "source": {"branch": {"name": "fix"}, "commit": {"hash": HEAD[:12]}},
        "destination": {"branch": {"name": "main"}, "commit": {"hash": BASE[:12]}},
    }


@pytest.mark.parametrize("provider,host,number,raw,head", [
    ("gitlab", "gitlab.com", 3, gitlab_mr, HEAD),
    ("bitbucket", "bitbucket.org", 4, bitbucket_pr, HEAD[:12]),
])
def test_source_adapters_poll_review_and_return_diffs_without_external_writes(
    client, monkeypatch, provider, host, number, raw, head,
):
    name = f"{host}/example/tool"
    project = make_project("External")
    db.init()
    scope = db.row("SELECT mcp_scope FROM projects WHERE id = ?", (project,))["mcp_scope"]
    monkeypatch.setattr(config, "SCM_PROJECT_MAP", f'{{"{scope}":["https://{name}"]}}')
    monkeypatch.setattr(config, "GITLAB_TOKEN", "mock-gitlab")
    monkeypatch.setattr(config, "BITBUCKET_TOKEN", "mock-bitbucket")

    def get(url, headers):
        if f"/{number}" in url:
            return raw()
        if "pullrequests?" in url:
            return {"values": [raw()]}
        return {"path_with_namespace": "example/tool", "full_name": "example/tool"}

    def get_list(url, headers):
        if "/diffs?" in url:
            return [{"new_path": "src/file.py", "diff": PATCH}]
        return [raw()]

    monkeypatch.setattr(review_http, "get_json", get)
    monkeypatch.setattr(review_http, "get_json_list", get_list)
    monkeypatch.setattr(review_http, "get_text", Mock(return_value=f"diff --git a/src/file.py b/src/file.py\n{PATCH}"))
    actor = Mock()
    actor.capabilities = review_providers.ReviewCapabilities(True, True)
    actor.review.return_value = review_providers.ReviewResult("Reviewed", [])
    monkeypatch.setattr(review_providers, "get_provider", Mock(return_value=actor))
    no_clone = Mock(side_effect=AssertionError("Should not clone an external source"))
    monkeypatch.setattr(github, "pr_worktree", no_clone)
    write = Mock()
    monkeypatch.setattr(github, "approve_pr", write)

    result = client.post("/api/repos", headers=HEADERS, json={
        "repo": f"https://{name}", "project_id": project, "review_existing": True,
    })
    assert result.status_code == 201, result.text
    assert result.json()["provider"] == provider
    service = Service()
    (pr_id,) = service.poll_all()
    assert service.review_pr(pr_id) is False
    assert db.row("SELECT review_status, reviewed_sha FROM pull_requests WHERE id = ?", (pr_id,)) == {
        "review_status": "done", "reviewed_sha": head,
    }
    request = actor.review.call_args.args[0]
    assert not request.allow_worktree and "+new" in request.prompt
    assert "Use the Read, Grep and Glob tools" not in request.prompt
    no_clone.assert_not_called()

    detail = client.get(f"/api/prs/{pr_id}").json()
    assert detail["pr"]["provider"] == provider and "post" not in detail["permissions"]
    response = client.get(f"/api/prs/{pr_id}/files")
    assert response.status_code == 200 and response.json()["files"][0]["path"] == "src/file.py"
    assert client.post(f"/api/prs/{pr_id}/approve", headers=HEADERS, json={}).status_code == 409
    write.assert_not_called()


def test_external_project_scope_and_provider_hosts_are_required(client, monkeypatch):
    project = make_project("External")
    net = Mock()
    monkeypatch.setattr(review_http, "get_json", net)
    assert client.post("/api/repos", headers=HEADERS, json={
        "repo": "https://gitlab.com/example/private", "project_id": project,
    }).status_code == 403
    assert source_control.normalize_repo("https://gitlab.com.example.net/team/repo") is None
    assert source_control.normalize_repo("https://gitlab.com/team/../private") is None
    net.assert_not_called()
