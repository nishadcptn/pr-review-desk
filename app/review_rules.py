"""Validated project and repository review preferences."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["high", "medium", "low"]
Category = Literal["bug", "security", "performance", "error-handling", "maintainability", "testing", "other"]
_SEVERITY_LEVEL = {"low": 0, "medium": 1, "high": 2}


class ReviewRules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instructions: str = Field(default="", max_length=3000)
    minimum_severity: Severity | None = None
    categories: list[Category] | None = Field(default=None, max_length=7)


def decode(value: str | None) -> ReviewRules:
    return ReviewRules.model_validate_json(value) if value else ReviewRules()


def for_api(row: dict) -> dict:
    return {**row, "review_rules": decode(row.get("review_rules")).model_dump()}


def keep_findings(findings: list[dict], project: ReviewRules, repo: ReviewRules) -> list[dict]:
    minimum = _SEVERITY_LEVEL[repo.minimum_severity or project.minimum_severity or "low"]
    categories = repo.categories if repo.categories is not None else project.categories
    return [
        finding for finding in findings
        if finding["category"] == "security"
        or (_SEVERITY_LEVEL[finding["severity"]] >= minimum
            and (categories is None or finding["category"] in categories))
    ]
