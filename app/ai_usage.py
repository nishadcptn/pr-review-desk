"""Persist redacted AI operation telemetry and enforce a daily request budget."""

from datetime import datetime, timezone
from math import isfinite
from time import monotonic

from . import config, db, review_providers


class BudgetExceeded(review_providers.ReviewProviderError):
    pass


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def run(provider: str, operation: str, call, *args):
    day = _today()
    with db.tx() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if config.AI_DAILY_CALL_LIMIT:
            count = conn.execute("SELECT COUNT(*) FROM ai_usage WHERE day = ?", (day,)).fetchone()[0]
            if count >= config.AI_DAILY_CALL_LIMIT:
                raise BudgetExceeded("The daily AI operation budget is exhausted")
        usage_id = conn.execute(
            "INSERT INTO ai_usage (day, provider, operation, status) VALUES (?, ?, ?, 'started')",
            (day, provider, operation),
        ).lastrowid
    started = monotonic()
    status, cost = "failed", None
    try:
        result = call(*args)
        amount = getattr(result, "cost_usd", None)
        if type(amount) in (int, float) and 0 <= amount <= 1_000_000 and isfinite(amount):
            cost = amount
        status = "succeeded"
        return result
    except Exception:
        raise review_providers.ReviewProviderError(f"AI provider {operation} failed") from None
    finally:
        db.execute("UPDATE ai_usage SET status = ?, duration_ms = ?, cost_usd = ? WHERE id = ?",
                   (status, int((monotonic() - started) * 1000), cost, usage_id))


def today() -> dict:
    day = _today()
    rows = db.rows(
        "SELECT provider, operation, status, COUNT(*) AS calls, SUM(duration_ms) AS duration_ms, "
        "SUM(cost_usd) AS known_cost_usd, COUNT(cost_usd) AS calls_with_cost "
        "FROM ai_usage WHERE day = ? GROUP BY provider, operation, status "
        "ORDER BY provider, operation, status",
        (day,),
    )
    return {"day_utc": day, "daily_limit": config.AI_DAILY_CALL_LIMIT, "operations": rows}
