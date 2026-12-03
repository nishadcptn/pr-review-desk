# Development progress

## 2026-12-03 00:03 IST

- Verified startup state. Integration branch at `1dbf13e`, production at `301c237`. Zero of 23 feature PRs merged. PR #21 is the draft release.
- Task 01 continues in PR #20 on `fix/github-pr-pagination`, originally at `1fcf21a` with passing CI, CodeQL, CodeRabbit and GitGuardian checks.
- Added coverage for duplicate page results and explicit state confirmation. Unknown GitHub states no longer close local PRs during polling or review startup.
- Local validation on Python 3.12 and Node.js 24: 93 backend tests passed, frontend type-check and build passed, and npm audit found no vulnerabilities. GitHub CI uses Node.js 22 and runs the package and Docker checks.
- Resume by confirming validation on the latest PR #20 revision. After merging to the integration branch, begin Task 02 and record the verified merge.

## 2026-12-03 00:09 IST

- Task 01 merged via PR #20 into release/roadmap-v1 at `d29febbfe0f420dd160e094b0f9f17d5b405155d`. 1 of 23 merged.
- GitHub CI run 46942064029 passed all four jobs for head `c4d9606`, including Docker and its critical-vulnerability gate. A separate attempt failed fetching the uv image from GHCR and was queued for retry at merge time.
- Local Ruff, backend import, npm package smoke test and locked Python runtime dependency audit passed alongside the earlier local checks. No UI or schema change.
- Task 02 starts on `fix/idempotent-finding-decisions`. Decision writes need an atomic claim and safe reconciliation after ambiguous GitHub responses.

## 2026-12-03 00:12 IST

- Task 02 adds a durable SQLite claim for finding acceptance and transactional compare-and-set behavior for decline and restore. Explicit client rejection permits retry. Ambiguous outcomes can be reconciled from the original GitHub comment without reissuing the write.
- 102 backend tests and Ruff passed, including restart recovery, audit idempotency and a dedicated SQLite migration test. CI to validate the merge candidate; confirm GitHub status before integration.
- Continuation: after the Task 02 feature PR merges, use its merge commit as the base for Task 03. Verify review snapshots against the actual fetched head and both diff retrieval paths.

## 2026-12-03 00:24 IST

- The maintainer made GitHub Actions advisory for the 23 feature PRs into release/roadmap-v1. Continue local validation, observe branch protection, and apply the full CI gate to PR #21.
- Task 02 merged via PR #22 at f42f10c1c8944395a40f7ba4fe36b4da4fd4036e after 102 local backend tests passed. GitHub Actions had no run on the feature head. Local frontend, migration, and package checks passed. The cloud Docker storage ran out of disk space.
- Task 03 binds the model and diff to the same fetched Git SHA and handles remote or locally observed snapshot changes before publishing results.
- Task 03 local validation: 107 backend tests, Ruff, the backend import check, and the frontend type-check and build passed. GitHub Actions is advisory for this feature PR.

## Task 04 continuation

- Task 03 merged via PR #23 at c9b146c87977f23e4cbf810627ef6d48a067da8e. Three of 23 items merged.
- The integrated diff viewer has paginated GitHub files, bounded patches, and inline finding annotations. 110 backend tests, Ruff and the frontend build passed. Complete source syntax highlighting and verify both themes, mobile layout and keyboard navigation before integration.

- Task 04 syntax highlighting and headless Chromium component checks completed. Desktop light and mobile dark passed file navigation, pagination, inline annotations, keyboard opening, and layout checks. npm audit reported zero vulnerabilities.

## Task 05 continuation

- Task 04 merged through PR #24 at bcd8fd12ba795f98733384a866dd6c3b14c174b4. Four of 23 items merged.
- Task 05 adds a provider contract and keeps Claude as the default. Local validation passed 112 backend tests and Ruff. Task 06 can extend the provider registry with independently configured adapters.

## Task 06 continuation

- Task 05 merged through PR #25 at df8f6cc3bde15ed1d4d54d8ca7f81cb3a515eaa3. Five of 23 items merged.
- Task 06 adds opt-in Codex, Gemini and local Ollama adapters. Validate against mocked requests and response fixtures without sending repository data or incurring API charges.
- Local validation passed 116 backend tests, Ruff, application import, and entrypoint shell syntax. Live provider authentication and model access were not exercised.

## Task 07 continuation

- Task 06 merged through PR #26 at 735c0c57cface235874b221c7433b61d91230150. Six of 23 items merged.
- Task 07 adds Playwright coverage of the production dashboard and CI wiring. Two Chromium tests, the production build, 116 backend tests and npm audit passed locally. Browser tests use mocked API responses.

## Task 08 continuation

- Task 07 merged through PR #27 at 2533c077b97433844505ea897dce43a252d3630d. Seven of 23 items merged.
- Task 08 adds project and repository review instructions and validated severity/category controls. Local validation passed 119 backend tests, Ruff, production build, and four Chromium tests.

## Task 09 continuation

- Task 08 merged via PR #28 at c70bc2299aee191b2340b4adc0ac97164772413e. Eight of 23 items merged.
- Task 09 links re-observed findings across snapshots, deduplicates within a review and preserves human decisions. Local validation passed 121 backend tests, Ruff and four Chromium tests with production build. The dashboard describes omitted findings as no longer reported.

## Task 10 continuation

- Task 09 merged through PR #29 at 7a64d3a9224c6853fec38ca71987a51ad2550f35. Nine of 23 items merged.
- Task 10 adds opt-in contextual PR chat, private bounded history, and a provider interface for tool-free answers. 124 backend tests, Ruff, production build and four Chromium tests passed. Live provider credentials were not exercised.

## Task 11 continuation

- Task 10 merged through PR #30 at 4a5ee8a9d70748f920db73c141e6091cab1f2cda. Ten of 23 items merged.
- Task 11 uses persisted review state and expiring SQLite leases, bounded retries and configurable worker concurrency. Local validation passed 127 backend tests, Ruff and import checks.

## Task 12 continuation

- Task 11 merged through PR #31 at d6c9d001fcbefe6a43865ab215790e9446bc54d7. Eleven of 23 items merged.
- Task 12 adds backend pagination, repository/state/author/review filters, sorting and debounced search. Local validation passed 129 backend tests, Ruff, build and five Chromium tests.

## Task 13 continuation

- Task 12 merged through PR #32 at f2738194f9f619dc1c08fcd8c9c752e176cadfe9. Twelve of 23 items merged.
- Task 13 persists project-scoped finding decisions and structured reasons. Local category relevance only changes the ordering of same-severity pending findings. 132 backend tests, Ruff, production build and five Chromium tests passed.

## Task 14 continuation

- Task 13 merged through PR #33 at 93b243dd7e06d127cdc3b197dfd74ef84a0bcf5c. Thirteen of 23 items merged.
- Task 14 stores changed-area counts and potential impact cues with evidence on each completed review. 134 backend tests, Ruff, production build and five Chromium tests passed locally.

## Task 15 continuation

- Task 14 merged through PR #34 at 62ed2482526bf94d49cad132ee09621e72ff5b22. Fourteen of 23 items merged.
- Task 15 adds scoped Jira criteria and an opt-in AI assessment. Local validation passed 136 backend tests, Ruff, production build and five Chromium tests. Live Jira credentials were not used.

## Task 16 continuation

- Task 15 merged through PR #35 at d01fa7f61db1604b2ca068e96643709dadffd645. Fifteen of 23 items merged.
- Task 16 generates proposed QA checks from changed paths and impact cues. 138 backend tests, Ruff, production build and five Chromium tests passed. The app does not execute the generated checks.

## Task 17 continuation

- Task 16 merged through PR #36 at 75819b8b8da52ba0fd8dc25862063094c7802bf9. Sixteen of 23 items merged.
- Task 17 adds opt-in independent verification using a tool-free provider call. 140 backend tests, Ruff, shell syntax, production build and five Chromium tests passed. Hosted verification was exercised with fixtures.

## Task 18 continuation

- Task 17 merged through PR #37 at a139ef741cc87f20fd9f4c52971ef5849036e9a6.
- Task 18 adds a daily AI operation budget and redacted telemetry. 142 backend tests and Ruff passed locally.

## Task 19 continuation

- Task 18 merged through PR #38 at 1da1d3bbebc7095943f11b33f5175d9df71a55cd.
- Task 19 pins Docker base manifests and npm, Claude Code, uv and Ruff. Verified registry manifests, Claude CLI restricted flags, frozen installs, 142 backend tests, lint, shell syntax and frontend build.

## Task 20 continuation

- Task 19 merged through PR #39 at c2c75a4a39c67e6990ef118885acf4c93b4f1972. Backend, frontend, package, Docker and secret checks passed in GitHub.
- Task 20 adds a disabled-by-default, project-scoped read-only MCP endpoint. 143 backend tests and Ruff passed locally.

## Task 21 continuation

- Task 20 merged through PR #40 at b51bfa1d7217e6b20d9ac6958c124d90a11143cf.
- Task 21 indexes review snapshot paths and displays bounded overlaps with other reviewed open PRs in the same repository. 144 backend tests, Ruff, production build and five Chromium tests passed.

## Task 22 continuation

- Task 21 merged through PR #41 at 992bf4b4800e8f33344c6fe65f1696480d2e6a88.
- Task 22 adds opt-in previews, explicit approval, isolated fix branches and fast-forward rollback. 145 backend tests, Ruff, production build and five Chromium tests passed. GitHub writes were verified with fixtures.

## Task 23 continuation

- Task 22 merged through PR #42 at 47367037ec848920bd8dc0b23f36c100852f1696. Its backend, browser, package, Docker and secret checks passed in GitHub.
- Task 23 adds scoped read-only GitLab.com and Bitbucket Cloud adapters. 148 backend tests, Ruff, production build and six Chromium tests passed. Provider requests were exercised with fixtures.

## Roadmap v1 integration complete

- Task 23 merged through PR #43 at 6b9da6e5e4d61763b9f817975568a26b4ab7c859. All 23 feature PRs merged into release/roadmap-v1.
- Local full validation passed 148 backend tests, Ruff, production build and six Chromium tests. Optional external integrations were exercised with fixtures.
- The release and upgrade notes are in ROADMAP_V1_RELEASE.md. PR #21 remains open for maintainer review and final GitHub checks.
