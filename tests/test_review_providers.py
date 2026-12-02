import json
from unittest.mock import Mock

import pytest

from app import config, review_http, review_providers


@pytest.mark.parametrize("name,response,url,headers", [
    ("codex", {"output": [{"type": "message", "content": [{"type": "output_text", "text": '{"findings":[]}'}]}]},
     "https://api.openai.com/v1/responses", {"Authorization": "Bearer fake"}),
    ("gemini", {"candidates": [{"content": {"parts": [{"text": '{"findings":[]}'}]}}]},
     "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent", {"x-goog-api-key": "fake"}),
    ("ollama", {"message": {"content": '{"findings":[]}'}},
     "http://127.0.0.1:11434/api/chat", {}),
])
def test_review_provider_requests(monkeypatch, tmp_path, name, response, url, headers):
    monkeypatch.setattr(config, "OPENAI_API_KEY", "fake")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    monkeypatch.setattr(config, "OLLAMA_PORT", "11434")
    post = Mock(return_value=response)
    monkeypatch.setattr(review_http, "post_json", post)
    provider = review_providers.get_provider(name)

    result = provider.review(review_providers.ReviewRequest(tmp_path, "diff text", "test-model"))

    assert result.findings == []
    endpoint, payload, request_headers = post.call_args.args
    assert (endpoint, request_headers) == (url, headers)
    assert "diff text" in json.dumps(payload)
    assert str(tmp_path) not in json.dumps(payload)
    assert not provider.capabilities.reads_worktree


def test_provider_rejects_malformed_output(monkeypatch, tmp_path):
    monkeypatch.setattr(review_http, "post_json", Mock(return_value={"message": {"content": "invalid"}}))
    with pytest.raises(review_providers.ReviewProviderError, match="valid findings"):
        review_providers.get_provider("ollama").review(
            review_providers.ReviewRequest(tmp_path, "diff", "test-model"),
        )
