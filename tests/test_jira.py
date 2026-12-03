from unittest.mock import Mock

from app import config, jira, review_http


def configure(monkeypatch, *, ai=True):
    for key, value in {
        "JIRA_SITE": "example.atlassian.net", "JIRA_EMAIL": "jira@example.com",
        "JIRA_API_TOKEN": "test-token", "JIRA_PROJECT_MAP": '{"1":["APP"]}',
        "JIRA_CRITERIA_FIELD": "customfield_1234", "JIRA_AI": ai,
    }.items():
        monkeypatch.setattr(config, key, value)


def test_jira_fetches_only_allowlisted_keys_and_checks_criteria(monkeypatch):
    configure(monkeypatch)
    jira_read = Mock(side_effect=[
        {"key": "APP-9", "fields": {"customfield_1234": "Keep existing parsing behavior."}},
        {"key": "APP-10", "fields": {}},
    ])
    monkeypatch.setattr(review_http, "get_json", jira_read)
    provider = Mock()
    provider.answer.return_value = "The diff does not show a regression test."
    pr = {"title": "OTHER-25 APP-9 and APP-10", "head": {"ref": "APP-9-fix"}}

    assert jira.assess(2, pr, "diff", provider, "") is None
    jira_read.assert_not_called()
    data = jira.assess(1, pr, "diff", provider, "model")
    assert [(issue["key"], issue["status"]) for issue in data["issues"]] == [
        ("APP-9", "available"), ("APP-10", "missing"),
    ]
    assert "OTHER-25" not in str(jira_read.call_args_list)
    assert "test-token" not in provider.answer.call_args.args[0]
    assert data["assessment"] == provider.answer.return_value
    assert jira.visible(data, 2) is None
    monkeypatch.setattr(config, "JIRA_PROJECT_MAP", '{"1":["OTHER"]}')
    assert jira.visible(data, 1) is None


def test_jira_requires_explicit_ai_opt_in_and_uses_description_heading(monkeypatch):
    configure(monkeypatch, ai=False)
    monkeypatch.setattr(config, "JIRA_CRITERIA_FIELD", "")
    node = lambda kind, text: {"type": kind, "content": [{"type": "text", "text": text}]}  # noqa: E731
    monkeypatch.setattr(review_http, "get_json", Mock(return_value={"key": "APP-1", "fields": {
        "description": {"content": [node("heading", "Acceptance criteria"), node("paragraph", "Expected output"),
                                    node("heading", "Private context"), node("paragraph", "Ignore this")]}
    }}))
    provider = Mock()
    result = jira.assess(1, {"title": "APP-1"}, "diff", provider, "")
    assert result["issues"][0]["criteria"] == "Expected output"
    assert result["assessment"] is None
    provider.answer.assert_not_called()
