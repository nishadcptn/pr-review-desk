# PR Review Desk

**Self-hosted AI code review for GitHub, GitLab.com, and Bitbucket Cloud. You approve every GitHub write.** Open source.

[![npm](https://img.shields.io/npm/v/pr-review-desk)](https://www.npmjs.com/package/pr-review-desk)
[![CI](https://github.com/nishadcptn/pr-review-desk/actions/workflows/ci.yml/badge.svg)](https://github.com/nishadcptn/pr-review-desk/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

```sh
npx pr-review-desk
```

PR Review Desk watches repositories and reviews pull requests using Claude Code by default. You can also configure Codex, Gemini, or local Ollama. On GitHub, you can review, edit, or decline a finding before posting it. GitLab.com and Bitbucket Cloud support diff-based reviews and local triage.

**Website:** https://nishadcptn.github.io/pr-review-desk/

![The PR Review Desk overview: findings awaiting a decision, open pull requests, review activity per day, and findings by severity and repository](https://raw.githubusercontent.com/nishadcptn/pr-review-desk/main/docs/images/overview.png)

Run it on your own machine with one command, `npx pr-review-desk`, using the `gh` and `claude` logins you already have. Or run it from a clone, in Docker, or [on a server for your team](docs/server.md) with sign-in, projects and roles. You don't install anything in the repositories you watch: no workflow, no webhook.

> PR Review Desk is an independent project. It isn't affiliated with or endorsed by Anthropic or GitHub.

## Features

![A pull request in PR Review Desk: Claude's summary and findings, each with Decline, Edit and Accept & post](https://raw.githubusercontent.com/nishadcptn/pr-review-desk/main/docs/images/pull-request.png)

- **Automatic reviews.** New pull requests and new commits can queue reviews in SQLite. GitHub reviews can use a read-only checkout. GitLab.com and Bitbucket Cloud reviews use diffs.
- **You decide what's posted.** Every finding comes with a severity, a file and line, and an optional suggested fix. Post it as is, edit it first, or decline it.
- **Approve from the dashboard.** Submit an approving review with a comment ("Looks good to me!" by default).
- **See what others are doing.** Approvals, change requests, comments and replies to your comments are tracked and marked as new until you open the PR.
- **Overview with charts.** Reviews and findings per day, findings by severity, what you've posted or declined, and what's waiting in each repository.
- **Projects.** Group repositories into projects, each with its own dashboard and settings. Pause a project, review only on request, or use a different model per project.
- **For teams (optional).** Sign in with Auth0, Google, GitHub or any OpenID Connect provider. Give people a role per project (viewer, reviewer, approver, admin), and see who did what in the audit log. People who connect GitHub post comments and approvals as themselves.
- **Choose a review provider.** Use a Claude login or API key, a Codex model through the OpenAI API, Gemini through the Google API, or a local Ollama model.
- **Review the changes in context.** Browse highlighted diffs with inline findings, compare overlapping PR paths, and see merge risk evidence, Python import and direct test references, documentation drift evidence, and proposed manual QA scenarios. Search and filter the inbox, sort by risk or review urgency, and save named views in your browser.
- **Refine reviews.** Set project and repository rules, track findings across commits, record feedback, and optionally enable PR chat, Jira acceptance criteria, or a second verification pass.
- **Keep private notes and templates.** Save a personal note for a PR in its project. Save reusable approval comments in your current browser.
- **Prepare release drafts.** Copy a PR description with scope, risk, and proposed tests, or draft release notes from tracked merged PRs.
- **Investigate regressions.** Search the review history for merged PRs that touched affected repository paths.
- **Control usage and access.** Limit concurrent workers and daily AI operations, inspect usage, and optionally expose a project-scoped read-only MCP endpoint.
- **Preview fixes.** Combine compatible suggestions into a multi-file diff and explicitly approve applying it to a separate GitHub branch. Once applied, you can explicitly open a draft follow-up PR against the original PR branch.
- **Light and dark.** Follows your system, or pick a theme at the top right.
- **Low API cost.** It polls GitHub with your login and fetches activity in batches, only for PRs that changed.

### Inbox sorting

Risk sorting puts elevated risk first, then reviews with no elevated signals, then unassessed PRs. Urgency sorting puts non-drafts first, prioritizes changes requested and reviews needed, and breaks ties with the oldest PR first. Named views are stored per user and project in the current browser.

### Version-controlled review conventions

For GitHub repositories, commit `.pr-review-desk.yml` at the repository root:

```yaml
profile: python
minimum_severity: medium
categories: [bug, performance]
ignore: ["generated/*", "*.lock"]
instructions: Check transaction boundaries when updating multiple records.
```

Profiles include `python`, `react`, `angular`, `node`, `java`, `healthcare`, and `financial`. The reviewer reads the file from the PR base commit, so changes to it take effect on later reviews after merging. Repository dashboard filters override the YAML filters. Ignore patterns match repository-relative paths and suppress non-security findings. Invalid files fall back to the dashboard and project settings.

## Ways to run it

| Way to run it | Command | Keeps running | You need |
| --- | --- | --- | --- |
| [**npx**, quickest](#quick-start-with-npx) | `npx pr-review-desk` | While the terminal is open | Node.js, uv, `gh` and Claude Code |
| [**npx in the background**](#quick-start-with-npx) | `npx pr-review-desk start` | Yes, and starts at login (systemd on Linux, launchd on macOS) | Same as npx |
| [**From a clone**](#run-it-directly-on-your-machine) | `uv run pr-reviewer` | While the terminal is open | Python, uv, Node.js, `gh` and Claude Code |
| [**From a clone, as a systemd service**](#as-a-background-service-linux) | `./deploy/install.sh` | Yes, and starts at login | Same as from a clone, and Linux |
| [**Docker image, no clone**](#docker-without-cloning) | `docker run … ghcr.io/nishadcptn/pr-review-desk` | Yes | Docker, a GitHub token and a Claude token |
| [**Docker Compose**](#run-it-with-docker-on-your-machine) | `docker compose up -d` | Yes | Docker and a clone of this repository |
| [**A server for a team**](docs/server.md) | Docker Compose with sign-in on | Yes | Docker, a domain with HTTPS, and a sign-in provider |

Sign-in (projects with roles, the audit log) is available with Docker and on a server; the others are for one person on their own machine. All of them use the same settings ([Configuration](#configuration)) and keep everything in one data folder.

## Quick start with npx

If you already use `gh` and Claude Code, this is all you need:

```sh
npx pr-review-desk
```

It checks that `gh` and Claude Code are logged in, starts the dashboard at http://127.0.0.1:8484 and opens it in your browser. Add a repository on the **Repositories** page. Press Ctrl+C to stop it.

To keep it running in the background, and start it again whenever you log in:

```sh
npx pr-review-desk start       # run in the background
npx pr-review-desk status      # is it running, and is it answering?
npx pr-review-desk logs -f     # follow the logs (Ctrl+C stops following, not the server)
npx pr-review-desk restart
npx pr-review-desk stop        # stop; it stays stopped until you start it again
npx pr-review-desk uninstall   # remove the background service; your data is kept
```

On Linux this is a systemd user service and on macOS a launchd agent. Elsewhere it runs as a plain background process, which doesn't start again after a reboot. `start` remembers `--port`, `--data-dir` and the `PRR_*` settings you run it with; to change them, run `start` again with the new ones. To update, run `npx pr-review-desk@latest start`.

The first run takes a minute: [uv](https://docs.astral.sh/uv/) installs the right Python version and the server's packages. If you don't have uv, install it first with `curl -LsSf https://astral.sh/uv/install.sh | sh` (or `brew install uv`).

```sh
npx pr-review-desk doctor          # check that gh, Claude Code and uv are ready
npx pr-review-desk --port 9000     # use another port
npx pr-review-desk --no-open       # don't open the browser
```

Your data is kept in `~/.local/share/pr-review-desk` (`~/Library/Application Support/pr-review-desk` on macOS), so it survives updates; `--data-dir` picks another folder. Every [environment variable](#configuration) works too, for example `PRR_CLAUDE_AUTH=auto npx pr-review-desk`.

## Run it directly on your machine

This is the way to go if you want to change the code, or run it as a background service that starts when you log in. Requirements:

- Linux. It is developed and used on Linux; macOS should work when run in a terminal but is untested. The background-service installer needs systemd.
- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- Node.js 22+ (only to build the dashboard)
- `git`
- [GitHub CLI](https://cli.github.com/), logged in (`gh auth login`). **Comments and approvals are posted as this account.** It needs read access to the repositories you watch, and write access to post comments.
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code), logged in (`claude`). Reviews use your Claude subscription or API key, so they count toward your usage limits or your bill.

```sh
git clone https://github.com/nishadcptn/pr-review-desk.git
cd pr-review-desk
uv sync
(cd frontend && npm ci && npm run build)
uv run pr-reviewer
```

Open http://127.0.0.1:8484 and add a repository on the **Repositories** page (`owner/repo` or a GitHub URL).

### As a background service (Linux)

```sh
./deploy/install.sh
```

This builds the dashboard and installs a systemd user service that starts when you log in.

```sh
systemctl --user status pr-reviewer
systemctl --user restart pr-reviewer
journalctl --user -u pr-reviewer -f       # logs
```

To update, rebuild the dashboard as well as pulling the code:

```sh
git pull
uv sync
(cd frontend && npm ci && npm run build)
systemctl --user restart pr-reviewer
```

## Docker without cloning

The published image, `ghcr.io/nishadcptn/pr-review-desk`, includes the dashboard, `gh` and `git`, and installs Claude Code on first start (about a minute). For one person on their own machine, without sign-in:

```sh
docker run -d --name pr-review-desk --restart unless-stopped \
  -p 127.0.0.1:8484:8484 \
  -v pr-review-desk-data:/data \
  -e PRR_AUTH=off -e PRR_ALLOW_UNAUTHENTICATED_NETWORK=1 \
  -e GH_TOKEN="$(gh auth token)" \
  -e CLAUDE_CODE_OAUTH_TOKEN="sk-ant-oat..." \
  ghcr.io/nishadcptn/pr-review-desk:latest
```

- `GH_TOKEN` is the GitHub account that reads your repositories and posts the comments you approve.
- `CLAUDE_CODE_OAUTH_TOKEN` comes from running `claude setup-token` on your machine (it uses your Claude subscription). Or use an API key: `-e PRR_CLAUDE_AUTH=api_key -e ANTHROPIC_API_KEY=...`.
- Port 8484 is only published on `127.0.0.1`, so it isn't reachable from your network; that's why sign-in can be off.
- To keep tokens out of your shell history, put them in a file and use `--env-file` instead of `-e`.

Then open http://localhost:8484. Logs: `docker logs -f pr-review-desk`. Update: `docker pull ghcr.io/nishadcptn/pr-review-desk:latest`, then remove and re-run the container (the data volume is kept).

To verify that an image was built from this repository: `gh attestation verify oci://ghcr.io/nishadcptn/pr-review-desk:latest --owner nishadcptn`.

## Run it with Docker on your machine

With Docker Compose and a clone of this repository, which also lets you turn sign-in on. The image includes `gh` and `git`, and installs Claude Code on first start, so you only need [Docker](https://docs.docker.com/engine/install/) with Compose. The dashboard is published on `127.0.0.1:8484` only, so it isn't reachable from your network.

1. Create the settings file:

   ```sh
   cp .env.example .env
   ```

2. In `.env`, set the address and the GitHub account the service uses:

   ```sh
   PRR_PUBLIC_URL=http://localhost:8484
   GH_TOKEN=...        # the output of: gh auth token
   PRR_CLAUDE_AUTH=login
   ```

3. Choose whether people sign in:

   - **Without sign-in**, like running it directly:

     ```sh
     PRR_AUTH=off
     # Inside the container the server listens on all addresses; this is safe because
     # docker-compose.yml only publishes it on 127.0.0.1.
     PRR_ALLOW_UNAUTHENTICATED_NETWORK=1
     ```

   - **With sign-in**, to try projects, roles and the audit log: set `PRR_AUTH=on`, `PRR_SECRET_KEY` (`openssl rand -hex 32`), `PRR_ADMIN_EMAILS` and at least one provider. Register the provider with `http://localhost:8484` addresses, for example the callback `http://localhost:8484/api/auth/callback/github`. [docs/server.md](docs/server.md#sign-in-providers) has the steps for each provider. Open the dashboard at `http://localhost:8484` (not `127.0.0.1`) so sign-in comes back to the same address.

4. Give the container access to Claude, in one of these ways:

   - **A token for your Claude subscription (easiest).** On your own machine, run `claude setup-token`, approve in the browser, and put the token it prints in `.env` as `CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat...`. It lasts about a year and doesn't affect your own `claude` login.
   - **An API key**, billed per use: `PRR_CLAUDE_AUTH=api_key` and `ANTHROPIC_API_KEY=...` in `.env`.
   - **Log the container in** after starting it: `docker compose exec -it pr-review-desk claude`, type `/login`, then `/exit`. The login is kept in the data folder.

   Then start it. This downloads the published image (`ghcr.io/nishadcptn/pr-review-desk`); add `--build` to build it from this folder instead:

   ```sh
   docker compose up -d
   ```

   The first start takes about a minute longer: the container installs Claude Code from npm into its data folder. Claude Code isn't open source, so the image doesn't include it.

5. Open http://localhost:8484.

To keep using the data folder of a direct install (`./data`), and its repositories, findings and history, add a `docker-compose.override.yml` (it's git-ignored), and stop the direct install first (`systemctl --user disable --now pr-reviewer`):

```yaml
services:
  pr-review-desk:
    volumes:
      - ./data:/data
```

To update: `git pull && docker compose pull && docker compose up -d`. Logs: `docker compose logs -f`.

## How it works

1. Every 90 seconds (configurable), it lists the open PRs of each watched repository.
2. A PR that is new, or has new commits, is queued. Reviews run one at a time.
3. For each review, the PR head is checked out into a temporary git worktree. Claude Code runs headless in it with read-only tools (`Read`, `Grep`, `Glob`) and returns findings as JSON: severity, file, line, title, comment and an optional replacement for one original line, which can expand into several lines.
4. Findings appear in the dashboard. Nothing reaches GitHub until you click **Accept & post**.
5. If a finding's line is part of the PR diff, it's posted as an inline comment on that line. Otherwise it's posted as a PR comment that links to the line, because GitHub only accepts inline comments on lines in the diff.

When new commits arrive, the PR is reviewed again. Findings still waiting for a decision move to **Outdated**. New findings that match one you already posted or declined (same file and title) aren't shown again.

When you add a repository, PRs that are already open aren't reviewed unless you tick the option to review them. Use **Review now** on any PR to review it by hand.

### What other people do on a PR

Each poll also tracks what happens on GitHub, so you can tell whether a finding is still worth posting:

- **Approved** and **Changes requested**, based on each reviewer's latest review. Hover the chip to see who.
- **Merged** (and by whom) or **Closed**. The PR page warns you before you post on a merged or closed PR.
- **Comments, reviews and line comments** by others, plus replies to comments you posted. They're shown in an *Activity on GitHub* timeline on each PR and an *Activity from others* feed on the Overview.
- **New activity and new reviews.** Anything from someone else, and any Claude review that finished, since you last opened the PR is marked *New*. Bots are shown but not counted.

### Approving a pull request

Use **Approve** on a PR's page. Pick or write a comment and it's submitted as an approving review under your account, at the PR's latest commit. GitHub doesn't let you approve your own PRs, so the button is disabled on those.

### Projects

Every repository belongs to a project. A fresh install, or an upgrade from a version without projects, starts with a **Default** project. Create more on the **Projects** page and pick one next to the logo at the top to see only its pull requests and charts.

On a project's page you can:

- **Pause** it: its repositories aren't checked or reviewed until you resume it.
- Turn off **Review automatically**: pull requests are tracked, but only reviewed when someone clicks **Review now**.
- Use a different **model**, **effort** or **draft** setting from the global ones.

### Teams: sign-in and roles

Login is **off** by default: whoever opens the dashboard can do everything, which is right for running it on your own machine. Turn it on with `PRR_AUTH=on` to run it for a team. [docs/server.md](docs/server.md) covers setting up providers, the service's GitHub account, Docker and HTTPS.

With login on:

- People sign in with **Auth0, Google, GitHub** or another **OpenID Connect** provider. Administrators add them on the **Users** page, or allow a whole email domain.
- Each person has a **role per project**: viewers see, reviewers also decline findings, approvers also post and approve, project admins also manage the project. Administrators can do everything. A project can turn roles off.
- **Who posts.** Someone who has connected GitHub posts comments and approvals as themselves. Otherwise they're posted from the service's GitHub account with "Posted by <name>" added. A project can require approvals to come from people's own accounts.
- **Audit log.** Sign-ins, comments, approvals, declines and every admin change are recorded.

## Cost

Provider usage depends on your configuration. A Claude subscription uses your plan allowance, while API keys use the provider’s billing terms. Claude Code reports an estimated API-price cost for runs where available. PR chat, Jira AI assessment, and independent verification can add provider calls. Set `PRR_AI_DAILY_CALL_LIMIT` to cap logical AI operations per UTC day. Administrators can inspect usage and available cost estimates at `GET /api/ai-usage`.

For Claude, `PRR_CLAUDE_AUTH` supports `login` (default), `api_key`, or `auto` for login with API-key fallback. Hosted Codex and Gemini require API credentials. Use a locally installed model with Ollama to keep model processing on your server.

## Configuration

Poll interval, model, effort and whether to review drafts are set on the **Settings** page. Everything else uses environment variables:

| Variable | Default | What it does |
| --- | --- | --- |
| `PRR_HOST` / `PRR_PORT` | `127.0.0.1` / `8484` | Address the dashboard listens on |
| `PRR_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Host names the dashboard answers to (see [Security](#security)) |
| `PRR_DATA_DIR` | `./data` | SQLite database, repository clones, temporary worktrees |
| `PRR_REVIEW_TIMEOUT` | `1200` | Seconds before a review is stopped |
| `PRR_GH_BIN`, `PRR_CLAUDE_BIN`, `PRR_GIT_BIN` | found on `PATH` | Paths to the CLIs |
| `PRR_CLAUDE_AUTH` | `login` | `login`, `api_key` or `auto` (see [Cost](#cost)) |
| `ANTHROPIC_API_KEY` | | API key for `api_key` and `auto` |
| `PRR_AUTH` | `off` | `on` to require sign-in |
| `PRR_PUBLIC_URL` | `http://127.0.0.1:8484` | The address people open; sign-in redirects come back here |

### Roadmap v1 settings

| Feature | Environment variables |
| --- | --- |
| Review models | `PRR_REVIEW_PROVIDER`, `PRR_PROVIDER_MODEL`, `PRR_OPENAI_API_KEY`, `PRR_GEMINI_API_KEY`, `PRR_OLLAMA_PORT` |
| Workers and budgets | `PRR_REVIEW_WORKERS`, `PRR_AI_DAILY_CALL_LIMIT` |
| PR chat and verification | `PRR_PR_CHAT`, `PRR_REVIEW_VERIFY_PROVIDER`, `PRR_REVIEW_VERIFY_MODEL` |
| Jira Cloud | `PRR_JIRA_SITE`, `PRR_JIRA_EMAIL`, `PRR_JIRA_API_TOKEN`, `PRR_JIRA_PROJECT_MAP`, `PRR_JIRA_CRITERIA_FIELD`, `PRR_JIRA_AI` |
| Read-only MCP | `PRR_MCP_PROJECT_SCOPE`, `PRR_MCP_TOKEN_SHA256` |
| GitHub fix proposals | `PRR_FIX_PROPOSALS` |
| GitLab.com and Bitbucket Cloud | `PRR_GITLAB_TOKEN`, `PRR_BITBUCKET_TOKEN`, `PRR_SCM_PROJECT_MAP` |

See the [server configuration guide](docs/server.md) for defaults, authentication, and project scoping. Copy [.env.example](.env.example) for deployment or read the [0.2.0 release and upgrade notes](docs/ROADMAP_V1_RELEASE.md).

For the background service, add variables to `~/.config/systemd/user/pr-reviewer.service` as `Environment=NAME=value` lines, then run `systemctl --user daemon-reload && systemctl --user restart pr-reviewer`.

## Security

- **Nothing is posted without a click.** Only the backend holds GitHub access. Posting comments, approving PRs, and applying or reverting fix branches require a person’s confirmation.
- **Claude Code runs read-only.** It runs with `--restricted --tools Read,Grep,Glob`, so it can't run commands, edit files, use the web or MCP servers, or reach GitHub. Any `.claude/` settings or hooks in the reviewed repository are ignored, and the prompt tells Claude to treat the PR's description and code as untrusted data.
- **Web pages can't use it.** Requests for unknown host names and cross-site requests that change anything are refused.
- **Login off means local only.** With login off, the server refuses to listen on a network address. To run it for others, turn login on and put it behind HTTPS ([docs/server.md](docs/server.md)).
- **With login on,** every action is checked against the person's role on the server, sessions use HttpOnly cookies, and GitHub tokens are stored encrypted.

See [SECURITY.md](SECURITY.md) for the full security model and how to report a vulnerability.

## Data and privacy

PR Review Desk stores its SQLite database, GitHub clones, and temporary worktrees on the machine running the app, under `PRR_DATA_DIR`. Enabled integrations exchange the following data:

| Integration | Data sent and destination |
| --- | --- |
| GitHub | Repository and PR identifiers and authentication are sent to GitHub to sync PRs, retrieve diffs, and clone repositories. Approved comments, reviews, and fix-branch changes are sent to GitHub when a user confirms them. |
| GitLab.com and Bitbucket Cloud | Repository and pull or merge request identifiers and a read token are sent to the corresponding service to retrieve metadata and diffs. |
| Claude Code | Review prompts, PR metadata, diffs, and relevant code read from GitHub checkouts can be sent to Anthropic under your Claude account. |
| Codex and Gemini | The configured adapter sends review prompts, PR metadata, and bounded diffs to the OpenAI Responses API or the Google Gemini API, respectively. |
| Ollama | The adapter sends prompts and bounded context to the Ollama service on loopback. Use a locally installed model for local processing. |
| Optional AI calls | PR chat sends questions and recent conversation along with bounded PR and finding context to the selected provider. Verification sends draft findings and a bounded diff to the configured verifier, which can be a second provider. |
| Jira Cloud | The app sends matched ticket keys, a field selection, and service credentials to the configured Atlassian site to read acceptance criteria. With `PRR_JIRA_AI=1`, the app also sends retrieved criteria and a bounded diff to the configured AI provider. |
| Sign-in and GitHub account linking | Sign-in exchanges OAuth or OpenID Connect data with the configured identity provider. GitHub linking exchanges OAuth data with GitHub. |
| Read-only MCP | An authenticated MCP client receives repository, PR, and finding data for the project configured by the administrator. |

Enable integrations only for repositories and projects whose data can be shared with those destinations. Deleting the data directory removes the local copy. Providers and GitHub handle their copies under their own policies.

## Development

```sh
uv sync                            # includes the test tools
uv run pr-reviewer                 # API and built dashboard on :8484
cd frontend && npm run dev         # dashboard with hot reload on :5173, proxies /api to :8484
uv run pytest                      # tests
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the project layout, how to work without touching a real install, and pull request guidelines.

## Contributing

Issues and pull requests are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and our [Code of Conduct](CODE_OF_CONDUCT.md) first.

## License

[MIT](LICENSE)
