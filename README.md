# PR Reviewer

A local service that watches GitHub repositories and has Claude Code review every new pull request. Nothing is posted to GitHub automatically: you read each finding in the dashboard, then **Accept & post**, **Edit** or **Decline** it. Accepted findings are posted as review comments under your own GitHub account.

## Requirements

All of these are already set up on this machine:

- `gh` logged in (`gh auth status`). Comments are posted as this account.
- `claude` (Claude Code) logged in. Reviews use your Claude plan.
- `git`, `uv` and Node.js (only needed to build the dashboard).

You don't add anything to the repositories you watch: no workflow, no webhook, no app. The service polls the GitHub API with your `gh` login.

## Run it

Run it as a background service that starts when you log in:

```sh
./deploy/install.sh
```

Or run it in a terminal:

```sh
uv sync
(cd frontend && npm ci && npm run build)
uv run pr-reviewer
```

Then open http://127.0.0.1:8484.

Service commands:

```sh
systemctl --user status pr-reviewer
systemctl --user restart pr-reviewer
journalctl --user -u pr-reviewer -f
```

## How it works

1. Every 90 seconds (configurable), it lists the open PRs of each watched repo.
2. A PR that is new, or has new commits, is queued. Reviews run one at a time.
3. For each review, the PR head is checked out into a temporary git worktree. Claude Code runs headless in it with read-only tools (`Read`, `Grep`, `Glob`) and returns findings as JSON: severity, file, line, title, comment and an optional one-line suggestion.
4. Findings appear in the dashboard. Nothing reaches GitHub until you click **Accept & post**.
5. If a finding's line is part of the PR diff, it is posted as an inline comment on that line. Otherwise it is posted as a PR comment that links to the line, because GitHub only accepts inline comments on lines in the diff.

When new commits arrive, the PR is reviewed again. Findings still waiting for a decision are moved to **Outdated**. New findings that match one you already posted or declined (same file and title) are not shown again.

## What other people do on a PR

Each poll also tracks what happens on GitHub, so you can see whether a finding is still worth posting:

- **Approved** and **Changes requested**, based on each reviewer's latest review. Hover the chip to see who.
- **Merged** (and by whom) or **Closed**. The PR page warns you before you post on a merged or closed PR.
- **Comments, reviews and line comments** by others, plus replies to comments you posted. They're shown in an *Activity on GitHub* timeline on each PR and in an *Activity from others* feed on the Overview.
- **New activity**: anything from someone else since you last opened the PR is marked *New*, and the sidebar shows how many PRs have some. Bots are shown but not counted.

Activity is fetched with one GraphQL request per 10 PRs, and only for PRs that changed since the last poll, so watching many PRs costs little API quota.

You can also **Approve** a PR from its page. You pick or write a comment ("Looks good to me!" by default), and it's submitted as an approving review under your account. GitHub doesn't let you approve your own PRs, so the button is disabled on those.

When you add a repository, PRs that are already open are not reviewed unless you tick the option to review them. Use **Review now** on any PR to review it by hand.

## Safety

- Claude Code runs with `--restricted --tools Read,Grep,Glob`. It can't run commands, edit files, use the web or MCP servers, or reach GitHub. Any `.claude/` settings or hooks inside the reviewed repo are ignored.
- The prompt tells Claude to treat the PR description and code as untrusted data.
- Only the backend holds GitHub access, and it only posts after you click a button.
- The dashboard has no login and listens on `127.0.0.1` only. Don't expose it on a network without adding authentication.

## Configuration

Poll interval, model, effort and whether to review drafts can be changed on the **Settings** page. Environment variables:

| Variable | Default |
| --- | --- |
| `PRR_PORT` / `PRR_HOST` | `8484` / `127.0.0.1` |
| `PRR_DATA_DIR` | `./data` (SQLite database, repo clones, temporary worktrees) |
| `PRR_REVIEW_TIMEOUT` | `1200` seconds |
| `PRR_GH_BIN`, `PRR_CLAUDE_BIN`, `PRR_GIT_BIN` | found on `PATH` |

## Development

```sh
uv run pr-reviewer                 # API on :8484
cd frontend && npm run dev         # dashboard with hot reload on :5173, proxies /api
```
