# PR Review Desk development

Read ROADMAP.md, docs/IMPLEMENTATION_PLAN.md, docs/DEVELOPMENT_PROGRESS.md and CONTRIBUTING.md before starting. Compare the roadmap against GitHub merge history.

- Work on one feature branch at a time. Start from the latest release/roadmap-v1 and open a feature PR into it. Verify the PR head, base, scope, local validation, branch protections, and review feedback before merging. For the 23 Roadmap v1 feature PRs targeting release/roadmap-v1, GitHub Actions runs are advisory unless branch protection requires them. Run and resolve the full CI suite on PR #21 before marking it ready for production review. Keep PR #21 under maintainer control for production release. Do not push to main or release/roadmap-v1 directly, bypass protections, enable auto-merge, or rewrite shared history.
- Preserve FastAPI, React, TypeScript, Vite, SQLite, authentication, the existing style system, npm distribution, and Docker support. Make migrations safe for existing installations.
- Enforce authorization and project isolation in the backend. Use parameterized SQL, validate inputs, encode outputs, encrypt stored credentials, and redact logs. Treat repository content, provider output, and webhooks as untrusted. Keep AI read-only by default and require human approval before external writes.
- Run applicable CI, security, migration, and UI checks. For UI changes, verify both themes, mobile and desktop, keyboard navigation, and accessibility. Keep sensitive findings private and resolve high or critical findings before merge.
- Record actual validation and blockers in the progress log. Count a feature only after its validated PR merges into release/roadmap-v1.
