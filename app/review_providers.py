"""Provider contracts for read-only pull request review."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Protocol

from . import config, review_http, reviewer


class ReviewProviderError(RuntimeError):
    """A review cannot be completed with the current provider or snapshot."""


@dataclass(frozen=True)
class ReviewRequest:
    worktree: Path
    prompt: str
    model: str = ""
    effort: str = ""
    allow_worktree: bool = True


@dataclass(frozen=True)
class ReviewResult:
    summary: str
    findings: list[dict]
    cost_usd: float | None = None
    duration_ms: int | None = None
    auth_mode: str | None = None
    qa_plan: object = None


@dataclass(frozen=True)
class ReviewCapabilities:
    reads_worktree: bool
    accepts_effort: bool


class ReviewProvider(Protocol):
    capabilities: ReviewCapabilities

    def review(self, request: ReviewRequest) -> ReviewResult: ...

    def answer(self, prompt: str, model: str) -> str: ...


class ClaudeProvider:
    capabilities = ReviewCapabilities(reads_worktree=True, accepts_effort=True)

    def review(self, request: ReviewRequest) -> ReviewResult:
        try:
            runner = reviewer.run_review if request.allow_worktree else reviewer.run_diff_review
            result = runner(request.worktree, request.prompt, model=request.model, effort=request.effort)
        except reviewer.ReviewError as error:
            raise ReviewProviderError(str(error)) from error
        return ReviewResult(
            summary=result["summary"],
            findings=result["findings"],
            cost_usd=result["cost_usd"],
            duration_ms=result["duration_ms"],
            auth_mode=result["claude_auth"],
            qa_plan=result.get("qa_plan"),
        )


    def answer(self, prompt: str, model: str) -> str:
        try:
            with TemporaryDirectory(prefix="prr-chat-") as directory:
                return reviewer.run_answer(Path(directory), prompt, model)
        except (reviewer.ReviewError, KeyError, TypeError):
            raise ReviewProviderError("Claude Code could not answer the question") from None


class PromptProvider:
    capabilities = ReviewCapabilities(reads_worktree=False, accepts_effort=False)

    def review(self, request: ReviewRequest) -> ReviewResult:
        prompt = (
            f"{request.prompt}\n\nReturn only a JSON object that matches this schema. "
            f"Use defensive findings and remediation. Do not provide exploit payloads or attack instructions.\n"
            f"{json.dumps(reviewer.FINDINGS_SCHEMA)}"
        )
        started = monotonic()
        try:
            result = json.loads(self.complete(request.model or config.PROVIDER_MODEL, prompt))
            if not isinstance(result, dict) or not isinstance(result.get("findings"), list):
                raise ValueError("Unexpected findings shape")
            findings = [
                cleaned
                for item in result["findings"]
                if isinstance(item, dict) and (cleaned := reviewer._clean(item))
            ]
        except review_http.ProviderHTTPError as error:
            raise ReviewProviderError(str(error)) from None
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            raise ReviewProviderError("Review provider did not return valid findings") from None
        return ReviewResult(str(result.get("summary", "")).strip(), findings,
                            duration_ms=int((monotonic() - started) * 1000), qa_plan=result.get("qa_plan"))

    def answer(self, prompt: str, model: str) -> str:
        try:
            result = json.loads(self.complete(
                model or config.PROVIDER_MODEL, prompt, schema=reviewer.ANSWER_SCHEMA,
            ))
            return result["answer"]
        except (review_http.ProviderHTTPError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            raise ReviewProviderError("The review provider could not answer the question") from None

    def complete(self, model: str, prompt: str, *, schema: dict = reviewer.FINDINGS_SCHEMA) -> str:
        raise NotImplementedError


class CodexProvider(PromptProvider):
    def complete(self, model: str, prompt: str, *, schema: dict = reviewer.FINDINGS_SCHEMA) -> str:
        response = review_http.post_json(
            "https://api.openai.com/v1/responses",
            {"model": model or "gpt-5.3-codex", "input": prompt, "store": False},
            {"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
        )
        return "".join(
            content["text"]
            for item in response["output"] if item.get("type") == "message"
            for content in item["content"] if content.get("type") == "output_text"
        )


class GeminiProvider(PromptProvider):
    def complete(self, model: str, prompt: str, *, schema: dict = reviewer.FINDINGS_SCHEMA) -> str:
        model = model or "gemini-2.5-flash"
        if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
            raise ReviewProviderError("Invalid Gemini model name")
        response = review_http.post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseJsonSchema": schema,
                },
            },
            {"x-goog-api-key": config.GEMINI_API_KEY},
        )
        return "".join(part.get("text", "") for part in response["candidates"][0]["content"]["parts"])


class OllamaProvider(PromptProvider):
    def complete(self, model: str, prompt: str, *, schema: dict = reviewer.FINDINGS_SCHEMA) -> str:
        if not model:
            raise ReviewProviderError("Ollama requires a locally installed model name")
        response = review_http.post_json(
            f"http://127.0.0.1:{config.OLLAMA_PORT}/api/chat",
            {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
             "format": schema},
            {},
        )
        return response["message"]["content"]


PROVIDERS: dict[str, ReviewProvider] = {
    "claude": ClaudeProvider(),
    "codex": CodexProvider(),
    "gemini": GeminiProvider(),
    "ollama": OllamaProvider(),
}


def get_provider(name: str) -> ReviewProvider:
    if name not in PROVIDERS:
        raise ReviewProviderError("Unknown review provider")
    return PROVIDERS[name]
