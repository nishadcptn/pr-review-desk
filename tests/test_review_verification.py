from unittest.mock import Mock

from app import config, review_providers, review_verification


def finding(severity, category):
    return {"severity": severity, "category": category, "path": "a.py", "line": 1,
            "title": "Potential issue", "body": "Evidence"}


def test_independent_verifier_only_withholds_unprotected_findings(monkeypatch):
    monkeypatch.setattr(config, "REVIEW_VERIFY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "REVIEW_VERIFY_MODEL", "second-model")
    provider = Mock()
    provider.answer.return_value = "[1,2,3]"
    resolve = Mock(return_value=provider)
    monkeypatch.setattr(review_providers, "get_provider", resolve)
    findings = [finding("medium", "bug"), finding("low", "security"), finding("high", "bug")]
    kept, status = review_verification.check(findings, "+example")
    assert kept == findings[1:]
    assert status == {"status": "done", "checked": 3, "withheld": 1}
    resolve.assert_called_once_with("gemini")
    assert provider.answer.call_args.args[1] == "second-model"


def test_bad_responses_and_large_diffs_fail_open(monkeypatch):
    monkeypatch.setattr(config, "REVIEW_VERIFY_PROVIDER", "gemini")
    provider = Mock()
    provider.answer.return_value = "[true]"
    monkeypatch.setattr(review_providers, "get_provider", Mock(return_value=provider))
    findings = [finding("low", "bug")]
    kept, status = review_verification.check(findings, "diff")
    assert kept == findings and status["status"] == "unavailable"
    kept, status = review_verification.check(findings, "d" * 45_001)
    assert kept == findings and status["status"] == "skipped_large_diff"
    provider.answer.assert_called_once()
