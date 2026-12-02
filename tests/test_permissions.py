"""Who may see and do what, with login off and on."""

import pytest

from app import db, github
from tests.conftest import HEADERS, add_member, make_pr, make_project, make_user, sign_in


@pytest.fixture
def fake_github(monkeypatch):
    """Record posts instead of sending them to GitHub."""
    calls = []

    def inline(full_name, number, commit_id, path, line, body, token=None):
        calls.append({"kind": "comment", "body": body, "token": token})
        return "https://github.com/acme/app/pull/1#c1"

    def approve(full_name, number, commit_id, body, token=None):
        calls.append({"kind": "approve", "body": body, "token": token})
        return "https://github.com/acme/app/pull/1#r1"

    monkeypatch.setattr(github, "post_inline_comment", inline)
    monkeypatch.setattr(github, "approve_pr", approve)
    return calls


# ---------------------------------------------------------------- login off

def test_login_off_user_can_do_everything(client, fake_github):
    data = make_pr(make_project("Main"))
    me = client.get("/api/me").json()
    assert me["auth_enabled"] is False and me["user"]["is_admin"] is True
    assert me["projects"][0]["permissions"] == ["view", "triage", "post", "approve", "manage"]
    r = client.post(f"/api/findings/{data['finding_id']}/accept", json={}, headers=HEADERS)
    assert r.status_code == 200, r.text
    # Posted from the gh account, with no "posted by" credit.
    assert fake_github[0]["token"] is None and "Posted by" not in fake_github[0]["body"]


def test_writes_need_the_header_and_a_known_host(client):
    data = make_pr(make_project("Main"))
    assert client.post(f"/api/findings/{data['finding_id']}/decline").status_code == 403
    assert client.get("/api/me", headers={"Host": "evil.example"}).status_code == 400


# ---------------------------------------------------------------- login on

def test_signed_out_gets_401_but_auth_config_is_public(client, auth_on):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/prs").status_code == 401
    assert client.get("/api/auth/config").json()["enabled"] is True


def test_non_member_cannot_see_the_project(client, auth_on):
    project = make_project("Secret")
    data = make_pr(project)
    sign_in(client, make_user("outsider@example.com"))
    assert client.get("/api/prs?state=all").json() == []
    assert client.get(f"/api/prs/{data['pr_id']}").status_code == 404
    assert client.get(f"/api/overview?project_id={project}").status_code == 404
    assert client.post(f"/api/findings/{data['finding_id']}/decline", headers=HEADERS).status_code == 404


@pytest.mark.parametrize(
    ("role", "decline", "post", "approve", "manage"),
    [
        ("viewer", 403, 403, 403, 403),
        ("reviewer", 200, 403, 403, 403),
        ("approver", 200, 200, 200, 403),
        ("admin", 200, 200, 200, 200),
    ],
)
def test_roles(client, auth_on, fake_github, role, decline, post, approve, manage):
    project = make_project("Team")
    data = make_pr(project)
    second = make_pr(project, number=2)
    user = make_user(f"{role}@example.com")
    add_member(user, project, role)
    sign_in(client, user)

    assert client.get(f"/api/prs/{data['pr_id']}").status_code == 200
    assert client.post(f"/api/findings/{second['finding_id']}/decline", headers=HEADERS).status_code == decline
    assert client.post(f"/api/findings/{data['finding_id']}/accept", json={}, headers=HEADERS).status_code == post
    assert client.post(f"/api/prs/{data['pr_id']}/approve", json={"body": "LGTM"}, headers=HEADERS).status_code == approve
    assert client.patch(f"/api/projects/{project}", json={"paused": True}, headers=HEADERS).status_code == manage


def test_roles_only_apply_to_their_project(client, auth_on, fake_github):
    a, b = make_project("A"), make_project("B")
    in_b = make_pr(b, repo="acme/b")
    user = make_user("split@example.com")
    add_member(user, a, "approver")
    add_member(user, b, "viewer")
    sign_in(client, user)
    assert client.post(f"/api/findings/{in_b['finding_id']}/accept", json={}, headers=HEADERS).status_code == 403


def test_roles_off_lets_any_signed_in_user_post_but_not_manage(client, auth_on, fake_github):
    project = make_project("Open", roles_enabled=0)
    data = make_pr(project)
    sign_in(client, make_user("anyone@example.com"))
    assert client.post(f"/api/findings/{data['finding_id']}/accept", json={}, headers=HEADERS).status_code == 200
    assert client.patch(f"/api/projects/{project}", json={"paused": True}, headers=HEADERS).status_code == 403


def test_only_admins_can_turn_roles_off(client, auth_on):
    project = make_project("Team")
    user = make_user("lead@example.com")
    add_member(user, project, "admin")
    sign_in(client, user)
    r = client.patch(f"/api/projects/{project}", json={"roles_enabled": False}, headers=HEADERS)
    assert r.status_code == 403


def test_disabled_user_is_signed_out(client, auth_on):
    user = make_user("gone@example.com")
    sign_in(client, user)
    db.execute("UPDATE users SET disabled = 1 WHERE id = ?", (user,))
    assert client.get("/api/me").status_code == 401


def test_admin_cannot_demote_themselves(client, auth_on):
    admin = make_user("admin@example.com", admin=True)
    sign_in(client, admin)
    r = client.patch(f"/api/users/{admin}", json={"is_admin": False}, headers=HEADERS)
    assert r.status_code == 409


def test_actions_are_audited(client, auth_on, fake_github):
    project = make_project("Team")
    data = make_pr(project)
    user = make_user("rahul@example.com")
    add_member(user, project, "approver")
    sign_in(client, user)
    client.post(f"/api/findings/{data['finding_id']}/accept", json={}, headers=HEADERS)
    entry = db.row("SELECT * FROM audit_log WHERE action = 'finding.post'")
    assert entry["actor"] == "rahul" and entry["finding_id"] == data["finding_id"]


# ---------------------------------------------------------------- posting identity

def test_without_github_connected_posts_from_service_account_with_credit(client, auth_on, fake_github):
    project = make_project("Team")
    data = make_pr(project)
    user = make_user("rahul@example.com")
    add_member(user, project, "approver")
    sign_in(client, user)
    client.post(f"/api/findings/{data['finding_id']}/accept", json={}, headers=HEADERS)
    assert fake_github[0]["token"] is None
    assert "Posted by rahul with PR Review Desk" in fake_github[0]["body"]
    finding = db.row("SELECT decided_by FROM findings WHERE id = ?", (data["finding_id"],))
    assert finding["decided_by"] == "rahul"


def test_with_github_connected_posts_as_the_user(client, auth_on, fake_github, monkeypatch):
    from app import auth

    project = make_project("Team")
    data = make_pr(project)
    user = make_user("rahul@example.com")
    add_member(user, project, "approver")
    auth._store_github(user, {"login": "rahul-gh", "token": "gho_secret", "scopes": "read:user,repo"})
    sign_in(client, user)
    client.post(f"/api/findings/{data['finding_id']}/accept", json={}, headers=HEADERS)
    assert fake_github[0]["token"] == "gho_secret"
    assert "Posted by" not in fake_github[0]["body"]
    assert db.row("SELECT posted_as FROM findings WHERE id = ?", (data["finding_id"],))["posted_as"] == "rahul-gh"
    # The token is stored encrypted.
    assert "gho_secret" not in db.row("SELECT github_token FROM users WHERE id = ?", (user,))["github_token"]


def test_project_can_require_own_github_for_approvals(client, auth_on, fake_github):
    project = make_project("Strict", require_own_github=1)
    data = make_pr(project)
    user = make_user("rahul@example.com")
    add_member(user, project, "approver")
    sign_in(client, user)
    r = client.post(f"/api/prs/{data['pr_id']}/approve", json={"body": "LGTM"}, headers=HEADERS)
    assert r.status_code == 403 and "own GitHub account" in r.json()["detail"]
    assert fake_github == []
    # Comments still work from the service account.
    assert client.post(f"/api/findings/{data['finding_id']}/accept", json={}, headers=HEADERS).status_code == 200


def test_login_scoped_github_token_cannot_post(client, auth_on, fake_github):
    from app import auth

    project = make_project("Team")
    data = make_pr(project)
    user = make_user("rahul@example.com")
    add_member(user, project, "approver")
    # Signed in with GitHub, but only with the sign-in scopes.
    auth._store_github(user, {"login": "rahul-gh", "token": "gho_x", "scopes": "read:user,user:email"})
    sign_in(client, user)
    assert client.get("/api/me").json()["user"]["can_post_as_self"] is False
    client.post(f"/api/findings/{data['finding_id']}/accept", json={}, headers=HEADERS)
    assert fake_github[0]["token"] is None


# ---------------------------------------------------------------- per-user "new"

def test_new_activity_is_tracked_per_user(client, auth_on):
    project = make_project("Team")
    data = make_pr(project)
    db.execute(
        "INSERT INTO pr_activity (pr_id, github_id, kind, author, created_at) "
        "VALUES (?, 'c1', 'comment', 'kesav', '2999-01-01T00:00:00Z')",
        (data["pr_id"],),
    )
    a, b = make_user("a@example.com"), make_user("b@example.com")
    add_member(a, project, "viewer")
    add_member(b, project, "viewer")
    sign_in(client, a)
    assert client.get("/api/prs").json()[0]["new_activity"] == 1
    db.execute("INSERT INTO pr_views (user_id, pr_id, last_viewed_at) VALUES (?, ?, '2999-12-31T00:00:00Z')",
               (a, data["pr_id"]))
    assert client.get("/api/prs").json()[0]["new_activity"] == 0
    sign_in(client, b)
    assert client.get("/api/prs").json()[0]["new_activity"] == 1


@pytest.mark.parametrize("admin_on", ["source", "destination", "both"])
def test_repo_move_requires_manage_in_both_projects(client, auth_on, admin_on):
    source = make_project("Source")
    destination = make_project("Destination")
    repo_id = make_pr(source)["repo_id"]
    user_id = make_user("manager@example.com")
    add_member(user_id, source, "viewer" if admin_on == "destination" else "admin")
    add_member(user_id, destination, "viewer" if admin_on == "source" else "admin")
    sign_in(client, user_id)

    response = client.patch(f"/api/repos/{repo_id}", json={"project_id": destination}, headers=HEADERS)

    expected_project = destination if admin_on == "both" else source
    assert response.status_code == (200 if admin_on == "both" else 403)
    assert db.row("SELECT project_id FROM repos WHERE id = ?", (repo_id,))["project_id"] == expected_project
    events = client.get("/api/audit").json()
    assert [event["action"] for event in events] == (["repo.move"] if admin_on == "both" else [])


def test_project_admin_audit_is_scoped_to_managed_projects(client, auth_on):
    managed = make_project("Managed")
    viewed = make_project("Viewed")
    admin_id = make_user("admin@example.com", admin=True)
    manager_id = make_user("manager@example.com")
    add_member(manager_id, managed, "admin")
    add_member(manager_id, viewed, "viewer")
    sign_in(client, admin_id)
    for project_id in [managed, viewed, managed]:
        assert client.patch(
            f"/api/projects/{project_id}", headers=HEADERS, json={"description": f"Project {project_id}"}
        ).status_code == 200
    sign_in(client, manager_id)

    first = client.get("/api/audit", params={"limit": 1})
    assert first.status_code == 200
    latest, = first.json()
    second = client.get("/api/audit", params={"before": latest["id"]})
    assert second.status_code == 200
    earlier, = second.json()
    assert latest["project_id"] == earlier["project_id"] == managed
    assert latest["id"] > earlier["id"]
    assert client.get("/api/audit", params={"project_id": viewed}).status_code == 404


def test_project_overrides_can_be_cleared_without_changing_other_settings(client):
    project_id = make_project("Team", model="project-model", effort="high", review_drafts=0, auto_review=0)

    response = client.patch(
        f"/api/projects/{project_id}", headers=HEADERS,
        json={"model": None, "effort": None, "review_drafts": None, "name": None},
    )

    assert response.status_code == 200
    project = response.json()
    assert [project[key] for key in ("model", "effort", "review_drafts")] == [None, None, None]
    assert (project["name"], project["auto_review"]) == ("Team", 0)


def test_project_with_repositories_cannot_be_deleted(client):
    project_id = make_project("Team")
    repo_id = make_pr(project_id)["repo_id"]

    response = client.delete(f"/api/projects/{project_id}", headers=HEADERS)

    assert response.status_code == 409
    assert db.row("SELECT project_id FROM repos WHERE id = ?", (repo_id,))["project_id"] == project_id
    assert project_id in [p["id"] for p in client.get("/api/projects").json()]


@pytest.mark.parametrize(
    "role, paused, expected",
    [("reviewer", 0, 200), ("reviewer", 1, 409), ("viewer", 0, 403)],
    ids=["manual-review", "paused", "viewer"],
)
def test_manual_review_requires_triage_and_active_project(client, auth_on, monkeypatch, role, paused, expected):
    from unittest.mock import Mock

    from app.service import service

    project_id = make_project("Team", paused=paused, auto_review=0)
    pr_id = make_pr(project_id)["pr_id"]
    user_id = make_user("member@example.com")
    add_member(user_id, project_id, role)
    sign_in(client, user_id)
    request_review = Mock()
    monkeypatch.setattr(service, "request_review", request_review)

    assert client.post(f"/api/prs/{pr_id}/review", headers=HEADERS).status_code == expected
    if expected == 200:
        request_review.assert_called_once_with(pr_id)
    else:
        request_review.assert_not_called()
