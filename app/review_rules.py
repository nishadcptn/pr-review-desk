"""Validated project and repository review preferences."""

from fnmatch import fnmatchcase
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from . import github

Severity = Literal["high", "medium", "low"]
Category = Literal["bug", "security", "performance", "error-handling", "maintainability", "testing", "other"]
_SEVERITY_LEVEL = {"low": 0, "medium": 1, "high": 2}


class ReviewRules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instructions: str = Field(default="", max_length=3000)
    minimum_severity: Severity | None = None
    categories: list[Category] | None = Field(default=None, max_length=7)


_PROFILES = {
    "python": "Check exception handling, async blocking, and resource cleanup.",
    "react": "Check effect dependencies, state synchronization, and accessible controls.",
    "angular": "Check observable lifecycles, dependency injection, and template accessibility.",
    "node": "Check promise rejection handling, event-loop blocking, and input validation.",
    "java": "Check resource ownership, transaction boundaries, and null handling.",
    "healthcare": "Check access boundaries, sensitive data handling, and clinical workflow edge cases.",
    "financial": "Check rounding, transaction idempotency, reconciliation, and audit history.",
}


class VersionedRules(ReviewRules):
    profile: Literal["python", "react", "angular", "node", "java", "healthcare", "financial"] | None = None
    ignore: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=40)


def read_versioned(worktree: Path, base: str) -> VersionedRules:
    """Read repository preferences from the verified base commit."""
    filename = ".pr-review-desk.yml"
    try:
        entry = github.git("ls-tree", base, "--", filename, cwd=worktree, timeout=2)
        if not entry.startswith(("100644 blob ", "100755 blob ")):
            return VersionedRules()
        blob = f"{base}:{filename}"
        if int(github.git("cat-file", "-s", blob, cwd=worktree, timeout=2)) > 16_384:
            return VersionedRules()
        raw = github.git("cat-file", "blob", blob, cwd=worktree, timeout=2)
        if any(isinstance(token, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken)) for token in yaml.scan(raw)):
            return VersionedRules()
        return VersionedRules.model_validate(yaml.safe_load(raw))
    except (github.GitHubError, ValueError, yaml.YAMLError, RecursionError):
        return VersionedRules()


def effective_repository(dashboard: ReviewRules, versioned: VersionedRules) -> VersionedRules:
    versioned_instructions = "\n".join(filter(None, (_PROFILES.get(versioned.profile, ""), versioned.instructions)))
    if dashboard.instructions:
        available = max(0, 2999 - len(dashboard.instructions))
        instructions = "\n".join(filter(None, (versioned_instructions[:available], dashboard.instructions)))
    else:
        instructions = versioned_instructions[:3000]
    return VersionedRules(
        instructions=instructions,
        minimum_severity=dashboard.minimum_severity or versioned.minimum_severity,
        categories=dashboard.categories if dashboard.categories is not None else versioned.categories,
        ignore=versioned.ignore,
    )


def decode(value: str | None) -> ReviewRules:
    return ReviewRules.model_validate_json(value) if value else ReviewRules()


def for_api(row: dict) -> dict:
    return {**row, "review_rules": decode(row.get("review_rules")).model_dump()}


def keep_findings(findings: list[dict], project: ReviewRules, repo: ReviewRules) -> list[dict]:
    minimum = _SEVERITY_LEVEL[repo.minimum_severity or project.minimum_severity or "low"]
    categories = repo.categories if repo.categories is not None else project.categories
    ignores = repo.ignore if isinstance(repo, VersionedRules) else []
    return [
        finding for finding in findings
        if finding["category"] == "security"
        or (_SEVERITY_LEVEL[finding["severity"]] >= minimum
            and (categories is None or finding["category"] in categories)
            and not any(fnmatchcase(finding.get("path") or "", pattern) for pattern in ignores))
    ]
