"""Startup checks and choosing how Claude Code is authenticated."""

import pytest

from app import config, reviewer


def test_login_off_on_network_address_is_refused(monkeypatch):
    monkeypatch.setattr(config, "HOST", "0.0.0.0")
    monkeypatch.setattr(config, "ALLOW_UNAUTHENTICATED_NETWORK", False)
    assert any("Login is off" in p for p in config.problems())
    monkeypatch.setattr(config, "ALLOW_UNAUTHENTICATED_NETWORK", True)
    assert config.problems() == []


def test_login_on_needs_secret_provider_and_admin(monkeypatch, auth_on):
    monkeypatch.setattr(config, "SECRET_KEY", "short")
    monkeypatch.setattr(config, "ADMIN_EMAILS", [])
    problems = " ".join(config.problems())
    assert "PRR_SECRET_KEY" in problems and "login provider" in problems and "PRR_ADMIN_EMAILS" in problems


def test_api_key_mode_needs_a_key(monkeypatch):
    monkeypatch.setattr(config, "CLAUDE_AUTH", "auto")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    assert any("ANTHROPIC_API_KEY" in p for p in config.problems())


@pytest.fixture
def runs(monkeypatch):
    calls = []

    def fake_run(cwd, prompt, model, effort, *, use_api_key):
        calls.append(use_api_key)
        if not use_api_key and fail_login:
            raise reviewer.ClaudeRunError("usage limit reached")
        return {"summary": "", "findings": [], "cost_usd": 0, "duration_ms": 1,
                "claude_auth": "api_key" if use_api_key else "login"}

    fail_login = True
    monkeypatch.setattr(reviewer, "_run_claude", fake_run)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "sk-test")
    return calls


def test_auto_falls_back_to_api_key(monkeypatch, runs):
    monkeypatch.setattr(config, "CLAUDE_AUTH", "auto")
    assert reviewer.run_review(None, "p")["claude_auth"] == "api_key"
    assert runs == [False, True]


def test_login_mode_does_not_fall_back(monkeypatch, runs):
    monkeypatch.setattr(config, "CLAUDE_AUTH", "login")
    with pytest.raises(reviewer.ClaudeRunError):
        reviewer.run_review(None, "p")
    assert runs == [False]


def test_api_key_mode_skips_the_login(monkeypatch, runs):
    monkeypatch.setattr(config, "CLAUDE_AUTH", "api_key")
    reviewer.run_review(None, "p")
    assert runs == [True]


def test_login_mode_hides_api_key_from_claude(monkeypatch, tmp_path):
    """An ANTHROPIC_API_KEY in the service's environment must not be used in login mode."""
    seen = {}

    def fake_subprocess_run(cmd, **kwargs):
        seen.update(kwargs["env"])
        raise FileNotFoundError

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    monkeypatch.setattr(reviewer.subprocess, "run", fake_subprocess_run)
    with pytest.raises(reviewer.ReviewError):
        reviewer._run_claude(tmp_path, "p", "", "", use_api_key=False)
    assert "ANTHROPIC_API_KEY" not in seen


def test_auto_fallback_does_not_log_provider_error(monkeypatch, tmp_path, caplog):
    detail = "synthetic private provider error"
    calls = []

    def run(cwd, prompt, model, effort, *, use_api_key):
        calls.append((cwd, prompt, model, effort, use_api_key))
        if not use_api_key:
            raise reviewer.ClaudeRunError(detail)
        return {"claude_auth": "api_key"}

    monkeypatch.setattr(config, "CLAUDE_AUTH", "auto")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "fake-key")
    monkeypatch.setattr(reviewer, "_run_claude", run)
    assert reviewer.run_review(tmp_path, "prompt", model="test-model", effort="high")["claude_auth"] == "api_key"
    assert calls == [
        (tmp_path, "prompt", "test-model", "high", False),
        (tmp_path, "prompt", "test-model", "high", True),
    ]
    assert "retrying with the API key" in caplog.text
    assert detail not in caplog.text


@pytest.mark.parametrize(
    "api_key, error",
    [
        ("", reviewer.ClaudeRunError("login failed")),
        ("fake-key", reviewer.ReviewError("invalid findings format")),
    ],
    ids=["no-key", "invalid-review-output"],
)
def test_auto_does_not_retry_without_a_key_or_for_invalid_findings(monkeypatch, tmp_path, api_key, error):
    calls = []

    def run(cwd, prompt, model, effort, *, use_api_key):
        calls.append(use_api_key)
        raise error

    monkeypatch.setattr(config, "CLAUDE_AUTH", "auto")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", api_key)
    monkeypatch.setattr(reviewer, "_run_claude", run)

    with pytest.raises(type(error)) as exc_info:
        reviewer.run_review(tmp_path, "prompt")

    assert exc_info.value is error
    assert calls == [False]


def test_unknown_review_provider_is_rejected_at_startup(monkeypatch):
    monkeypatch.setattr(config, "REVIEW_PROVIDER", "missing")
    assert any("PRR_REVIEW_PROVIDER" in problem for problem in config.problems())


def test_claude_provider_translates_runner_result(monkeypatch, tmp_path):
    from app import review_providers

    monkeypatch.setattr(reviewer, "run_review", lambda *args, **kwargs: {
        "summary": "Summary", "findings": [], "cost_usd": 0.5, "duration_ms": 150, "claude_auth": "login",
    })
    provider = review_providers.get_provider("claude")
    assert provider.capabilities.reads_worktree
    assert provider.review(review_providers.ReviewRequest(tmp_path, "Prompt")) == review_providers.ReviewResult(
        "Summary", [], 0.5, 150, "login",
    )
