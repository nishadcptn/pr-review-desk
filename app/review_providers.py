"""Provider contracts for read-only pull request review."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from . import reviewer


class ReviewProviderError(RuntimeError):
    """A review cannot be completed with the current provider or snapshot."""


@dataclass(frozen=True)
class ReviewRequest:
    worktree: Path
    prompt: str
    model: str = ""
    effort: str = ""


@dataclass(frozen=True)
class ReviewResult:
    summary: str
    findings: list[dict]
    cost_usd: float | None = None
    duration_ms: int | None = None
    auth_mode: str | None = None


@dataclass(frozen=True)
class ReviewCapabilities:
    reads_worktree: bool
    accepts_effort: bool


class ReviewProvider(Protocol):
    capabilities: ReviewCapabilities

    def review(self, request: ReviewRequest) -> ReviewResult: ...


class ClaudeProvider:
    capabilities = ReviewCapabilities(reads_worktree=True, accepts_effort=True)

    def review(self, request: ReviewRequest) -> ReviewResult:
        try:
            result = reviewer.run_review(request.worktree, request.prompt, model=request.model, effort=request.effort)
        except reviewer.ReviewError as error:
            raise ReviewProviderError(str(error)) from error
        return ReviewResult(
            summary=result["summary"],
            findings=result["findings"],
            cost_usd=result["cost_usd"],
            duration_ms=result["duration_ms"],
            auth_mode=result["claude_auth"],
        )


PROVIDERS: dict[str, ReviewProvider] = {"claude": ClaudeProvider()}


def get_provider(name: str) -> ReviewProvider:
    if name not in PROVIDERS:
        raise ReviewProviderError("Unknown review provider")
    return PROVIDERS[name]
