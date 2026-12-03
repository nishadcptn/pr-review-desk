"""Keep the selected posting identity through the GitHub CLI boundary."""

import json
import os
from unittest.mock import Mock

import pytest

from app import github


@pytest.mark.parametrize("token", [None, "fake-user-token"], ids=["service-account", "personal-account"])
@pytest.mark.parametrize(
    "post, args, endpoint, expected_payload",
    [
        (
            github.post_inline_comment, ("acme/app", 3, "abc123", "a.py", 5, "Check this"),
            "repos/acme/app/pulls/3/comments",
            {"commit_id": "abc123", "path": "a.py", "line": 5, "side": "RIGHT", "body": "Check this"},
        ),
        (
            github.post_general_comment, ("acme/app", 3, "Check this"),
            "repos/acme/app/issues/3/comments", {"body": "Check this"},
        ),
        (
            github.approve_pr, ("acme/app", 3, "abc123", ""),
            "repos/acme/app/pulls/3/reviews", {"commit_id": "abc123", "event": "APPROVE"},
        ),
    ],
    ids=["inline-comment", "general-comment", "approval"],
)
def test_posting_token_is_local_to_gh_command(monkeypatch, token, post, args, endpoint, expected_payload):
    monkeypatch.setenv("GH_TOKEN", "fake-service-token")
    url = "https://github.com/acme/app/pull/3"
    include = ["--include"] if post is not github.approve_pr else []
    response = json.dumps({"html_url": url})
    if include:
        response = f"HTTP/2.0 201 Created\nContent-Type: application/json\n\n{response}"
    run = Mock(return_value=response)
    monkeypatch.setattr(github, "_run", run)

    assert post(*args, token=token) == url

    run.assert_called_once()
    assert run.call_args.args[0][1:] == ["api", "-X", "POST", endpoint, *include, "--input", "-"]
    assert json.loads(run.call_args.kwargs["input"]) == expected_payload
    env = run.call_args.kwargs["env"]
    if token is None:
        assert env is None  # Inherit the service's configured credentials.
    else:
        assert env["GH_TOKEN"] == token
    assert os.environ["GH_TOKEN"] == "fake-service-token"


@pytest.mark.parametrize("status, error_type", [(422, github.GitHubRejected), (502, github.GitHubError)])
def test_failed_comment_uses_http_status_instead_of_cli_message(monkeypatch, status, error_type):
    from subprocess import CompletedProcess

    monkeypatch.setattr(
        github.subprocess, "run",
        Mock(return_value=CompletedProcess([], 1, f"HTTP/2.0 {status}\n\n{{}}", "gh: Example (HTTP 422)")),
    )
    with pytest.raises(error_type) as error:
        github.post_general_comment("acme/app", 3, "Check this")
    assert type(error.value) is error_type
