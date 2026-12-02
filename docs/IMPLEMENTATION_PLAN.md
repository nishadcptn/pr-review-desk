# Roadmap implementation plan

Implement in the order below. Apply the release, security and validation requirements in AGENTS.md to every feature.

## Core reliability

### 01. Open PR pagination and safe reconciliation

Fetch all pages, deduplicate by PR number, fail safely on a partial listing, and transition local state only on confirmed GitHub states. Cover page boundaries, duplicates, failures, and missing or unknown confirmation in tests.

### 02. Concurrency-safe finding decisions

Preserve authorization and human approval while ensuring simultaneous or repeated decisions post at most one comment. Test recovery after external or local failure.

Acceptance records an atomic SQLite claim before issuing a GitHub write. A retry reconciles an ambiguous result using the original comment marker. Explicit GitHub rejection releases the claim. A crash before GitHub receives the request can leave an unresolved claim. GitHub does not provide a comment idempotency key or definitive negative receipt, so the app keeps the claim in that case to avoid duplicate posts.

### 03. Immutable commit snapshots

Associate reviews and findings with an immutable head SHA. Detect head changes, preserve prior review history, and requeue when eligible.

## Core product improvements

### 04. Integrated diff viewer

Show changed files and highlighted diffs with inline finding locations. Verify navigation, large diffs, themes, and responsive layouts.

### 05. Provider-neutral AI architecture

Standardize provider configuration, capabilities, calls, results and errors. Preserve the existing Claude review behavior.

### 06. Codex, Gemini and local adapters

Implement supported Codex, Gemini, and local model adapters. Document authentication, model selection, permissions, and runtime limits.

### 07. Frontend and E2E tests

Add CI-backed component and E2E tests for authentication, reviews, decisions, themes, and accessibility.

### 08. Configurable review rules

Validate scoped project and repository review rules. Retain defaults and enforce security constraints independently of custom instructions.

### 09. Finding lifecycle and incremental reviews

Classify persistent, resolved and new findings across head SHAs. Deduplicate and retain history.

### 10. Contextual PR chat

Support read-only chat with authorized PR, diff, and finding context and scoped history.

### 11. Durable jobs and bounded concurrency

Persist job state in SQLite. Test restart recovery, bounded concurrency, retries, and deduplication.

### 12. Paginated inbox and filters

Add backend pagination, search, sorting and filters by repository, state, author, and review status. Preserve inbox interactions.

## Intelligent workflows

### 13. Persistent review feedback

Record structured decisions and feedback. Use authorized, project-scoped history to improve relevance.

### 14. Risk and impact analysis

Report affected components and risks with evidence and distinguish model estimates.

### 15. Jira acceptance criteria

Retrieve authorized Jira criteria, map PRs to tickets, and report gaps against the criteria.

### 16. QA test plans

Generate functional, regression, negative, edge-case and defensive security scenarios with expected outcomes and distinguish execution status.

### 17. Multi-agent verification

Verify findings in an independent, bounded stage. Retain provider permissions and human approval gates.

### 18. Usage budgets and observability

Track usage, duration and retries, enforce configurable limits, redact secrets, and estimate cost when supported.

### 19. Pinned CLI versions

Pin relevant CLI and dependency versions and validate upgrades across supported installation methods.

## Platform expansion

### 20. Read-only MCP server

Expose authenticated, read-only MCP retrieval for permitted repositories, PRs and findings. Validate inputs and enforce project isolation.

### 21. Repository intelligence and cross-PR analysis

Identify related PRs, dependencies and overlapping changes with scoped access and bounded resources.

### 22. Human-approved multi-file fixes

Generate and validate reviewable multi-file patches with explicit human approval for external application, conflict checks, and rollback.

### 23. GitLab and Bitbucket adapters

Support GitLab and Bitbucket review inputs via provider adapters. Preserve GitHub behavior and document capability gaps.
