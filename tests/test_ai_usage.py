from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from app import ai_usage, config, db, review_providers
from tests.conftest import make_user, sign_in


def test_daily_budget_is_reserved_atomically(monkeypatch):
    monkeypatch.setattr(config, "AI_DAILY_CALL_LIMIT", 1)
    provider = Mock(return_value=review_providers.ReviewResult("summary", [], cost_usd=0.01))
    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(ai_usage.run, "claude", "review", provider) for _ in range(2)]
    assert sum(isinstance(call.exception(), ai_usage.BudgetExceeded) for call in calls) == 1
    provider.assert_called_once()
    assert ai_usage.today()["operations"][0]["known_cost_usd"] == 0.01


def test_usage_redacts_provider_errors_and_is_admin_only(client, auth_on):
    with pytest.raises(review_providers.ReviewProviderError, match="AI provider review failed"):
        ai_usage.run("claude", "review", Mock(side_effect=RuntimeError("secret data")))
    assert "secret data" not in str(db.rows("SELECT * FROM ai_usage"))
    sign_in(client, make_user("viewer@example.com"))
    assert client.get("/api/ai-usage").status_code == 403
    sign_in(client, make_user("admin@example.com", admin=True))
    assert client.get("/api/ai-usage").json()["operations"][0]["status"] == "failed"
