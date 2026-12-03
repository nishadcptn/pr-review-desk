# PR Review Desk 0.2.0 release notes

## What changed

- GitHub sync paginates and confirms closures. Finding decisions survive concurrent requests and ambiguous posting responses. Review records remain tied to immutable commits.
- The dashboard adds a diff viewer, paginated inbox, project and repository review rules, finding lifecycle, private PR chat, and persistent feedback. SQLite retains review jobs across restarts and limits worker concurrency.
- Review providers include Claude, Codex, Gemini, and Ollama. Reviews can include path-based impact, optional Jira acceptance criteria, proposed QA plans, and independent finding verification. Administrators can inspect daily AI usage and set an operation budget.
- The release pins container and review tooling versions. It adds read-only MCP, cross-PR path overlap, human-approved fix branches, and read-only GitLab and Bitbucket Cloud adapters.
- Chromium tests cover the browser workflow, and GitHub Actions validates the backend, frontend, npm package, and Docker image.

## Upgrade

1. Stop existing workers and back up the SQLite database and its associated data directory before upgrading. Keep the old application version and backup available for rollback.
2. Upgrade the package or rebuild the container from the reviewed release revision. Use the existing installation instructions in [server setup](server.md). Startup applies additive SQLite migrations.
3. Start one instance, confirm project access, check review queue recovery, and run a review on an approved test repository. If multiple processes share a database, give them the same worker concurrency setting.
4. Review provider and credential settings before enabling optional integrations. Jira, PR chat, independent verification, MCP, fix proposals, and external source control use explicit deployment configuration. The default GitHub and Claude setup remains supported.
5. If rollback is needed, stop workers, restore the old version and its matching database backup, and inspect any approved external fix branches separately. Restoring SQLite cannot revert actions already applied on GitHub.

External integrations require valid service credentials and supported providers. Generated QA plans and AI assessments describe proposed checks and estimates. They do not record executed application tests.
