from app import db
from tests.conftest import HEADERS, add_member, make_pr, make_project, make_user, sign_in


def test_review_notes_are_scoped_to_the_reviewer_and_project(client, auth_on):
    project = make_project("Team")
    other_project = make_project("Other")
    record = make_pr(project)
    path = f"/api/prs/{record['pr_id']}/private-note"
    alice, bob = [make_user(f"{name}@example.com") for name in ("alice", "bob")]
    for user in (alice, bob):
        add_member(user, project, "reviewer")
    add_member(alice, other_project, "reviewer")

    sign_in(client, alice)
    response = client.put(path, headers=HEADERS, json={"body": "Internal draft"})
    assert response.status_code == 200, response.text
    assert client.get(path).json() == {"body": "Internal draft"}
    sign_in(client, bob)
    assert client.get(path).json() == {"body": ""}

    db.execute("UPDATE repos SET project_id = ? WHERE id = ?", (other_project, record["repo_id"]))
    assert client.get(path).status_code in (403, 404)
    sign_in(client, alice)
    assert client.get(path).json() == {"body": ""}


def test_local_mode_can_save_edit_and_clear_a_note(client):
    record = make_pr(make_project("Local"))
    path = f"/api/prs/{record['pr_id']}/private-note"
    for body in ("First note", "Revised note", ""):
        response = client.put(path, headers=HEADERS, json={"body": body})
        assert response.status_code == 200, response.text
        assert client.get(path).json() == {"body": body}
