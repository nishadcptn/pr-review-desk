from unittest.mock import Mock

from app import github
from tests.conftest import make_pr, make_project, make_user, sign_in


def test_pr_files_are_paginated_and_bound_to_head(client, monkeypatch):
    pr = make_pr(make_project("Team"))
    snapshot = {"head": {"sha": "abc123"}, "base": {"sha": "base"}, "changed_files": 41}
    monkeypatch.setattr(github, "get_pr", Mock(return_value=snapshot))
    files = Mock(return_value=[{"filename": "a.py", "status": "modified", "patch": "+" * 24001}])
    monkeypatch.setattr(github, "gh_api", files)

    response = client.get(f"/api/prs/{pr['pr_id']}/files?page=2")

    assert response.status_code == 200
    data = response.json()
    assert data["head_sha"] == "abc123" and data["has_next"]
    assert data["files"][0]["truncated"] and len(data["files"][0]["patch"]) == 24000
    files.assert_called_once_with("repos/acme/app/pulls/1/files?per_page=20&page=2")


def test_pr_files_reject_a_changed_snapshot(client, monkeypatch):
    pr = make_pr(make_project("Team"))
    before = {"head": {"sha": "abc123"}, "base": {"sha": "base"}}
    after = {**before, "head": {"sha": "other"}}
    monkeypatch.setattr(github, "get_pr", Mock(side_effect=[before, after]))
    monkeypatch.setattr(github, "gh_api", Mock(return_value=[]))

    assert client.get(f"/api/prs/{pr['pr_id']}/files").status_code == 409


def test_pr_files_requires_project_access(client, auth_on, monkeypatch):
    pr = make_pr(make_project("Team"))
    sign_in(client, make_user("viewer@example.com"))
    remote = Mock()
    monkeypatch.setattr(github, "get_pr", remote)

    assert client.get(f"/api/prs/{pr['pr_id']}/files").status_code in (403, 404)
    remote.assert_not_called()
