# PR Reviewer

A local service that watches your GitHub repositories and has [Claude Code](https://docs.anthropic.com/en/docs/claude-code) review every new pull request. **Nothing is posted automatically.** You read each finding in a dashboard, then **Accept & post**, **Edit** or **Decline** it. Accepted findings are posted as review comments under your own GitHub account.

It runs entirely on your machine, using the `gh` and `claude` logins you already have. You don't install anything in the repositories you watch: no GitHub App, no workflow, no webhook.

> PR Reviewer is an independent project. It isn't affiliated with or endorsed by Anthropic or GitHub.

## Features

- **Automatic reviews.** New pull requests, and new commits on existing ones, are reviewed by Claude Code in a read-only checkout.
- **You decide what's posted.** Every finding comes with a severity, a file and line, and an optional suggested fix. Post it as is, edit it first, or decline it.
- **Approve from the dashboard.** Submit an approving review with a comment ("Looks good to me!" by default).
- **See what others are doing.** Approvals, change requests, comments and replies to your comments are tracked and marked as new until you open the PR.
- **Overview with charts.** Reviews and findings per day, findings by severity, what you've posted or declined, and what's waiting in each repository.
- **Low API cost.** It polls GitHub with your login and fetches activity in batches, only for PRs that changed.

## Requirements

- Linux. It is developed and used on Linux; macOS should work when run in a terminal but is untested. The background-service installer needs systemd.
- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- Node.js 22+ (only to build the dashboard)
- `git`
- [GitHub CLI](https://cli.github.com/), logged in (`gh auth login`). **Comments and approvals are posted as this account.** It needs read access to the repositories you watch, and write access to post comments.
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code), logged in (`claude`). Reviews use your Claude subscription or API key, so they count toward your usage limits or your bill.

## Quick start

```sh
git clone https://github.com/nishadcptn/pr-reviewer.git
cd pr-reviewer
uv sync
(cd frontend && npm ci && npm run build)
uv run pr-reviewer
```

Open http://127.0.0.1:8484 and add a repository on the **Repositories** page (`owner/repo` or a GitHub URL).

### Run it as a background service (Linux)

```sh
./deploy/install.sh
```

This builds the dashboard and installs a systemd user service that starts when you log in.

```sh
systemctl --user status pr-reviewer
systemctl --user restart pr-reviewer      # after pulling updates
journalctl --user -u pr-reviewer -f       # logs
```

## How it works

1. Every 90 seconds (configurable), it lists the open PRs of each watched repository.
2. A PR that is new, or has new commits, is queued. Reviews run one at a time.
3. For each review, the PR head is checked out into a temporary git worktree. Claude Code runs headless in it with read-only tools (`Read`, `Grep`, `Glob`) and returns findings as JSON: severity, file, line, title, comment and an optional one-line suggestion.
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

## Cost

Each review is one headless Claude Code run. The dashboard shows the cost Claude Code reports for each run, and the total for the last 7 days. That figure is what the run would cost at API prices:

- With a **Claude subscription**, you aren't billed that amount; it counts toward your plan's usage limits.
- With an **API key**, it's roughly what you pay.

To control usage, choose a model and effort level on the **Settings** page, leave **review drafts** off, and only tick "review open PRs" when adding a repository if you mean it.

## Configuration

Poll interval, model, effort and whether to review drafts are set on the **Settings** page. Everything else uses environment variables:

| Variable | Default | What it does |
| --- | --- | --- |
| `PRR_HOST` / `PRR_PORT` | `127.0.0.1` / `8484` | Address the dashboard listens on |
| `PRR_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Host names the dashboard answers to (see [Security](#security)) |
| `PRR_DATA_DIR` | `./data` | SQLite database, repository clones, temporary worktrees |
| `PRR_REVIEW_TIMEOUT` | `1200` | Seconds before a review is stopped |
| `PRR_GH_BIN`, `PRR_CLAUDE_BIN`, `PRR_GIT_BIN` | found on `PATH` | Paths to the CLIs |

For the background service, add variables to `~/.config/systemd/user/pr-reviewer.service` as `Environment=NAME=value` lines, then run `systemctl --user daemon-reload && systemctl --user restart pr-reviewer`.

## Security

- **Nothing is posted without a click.** Only the backend holds GitHub access, and it only posts or approves when you press a button.
- **Claude Code runs read-only.** It runs with `--restricted --tools Read,Grep,Glob`, so it can't run commands, edit files, use the web or MCP servers, or reach GitHub. Any `.claude/` settings or hooks in the reviewed repository are ignored, and the prompt tells Claude to treat the PR's description and code as untrusted data.
- **The dashboard is for you only.** It has no login and listens on `127.0.0.1`. Requests for unknown host names and cross-site requests that change anything are refused, so web pages you visit can't use it. **Don't expose it on a network** without putting your own authentication in front of it.

See [SECURITY.md](SECURITY.md) for the full security model and how to report a vulnerability.

## Data and privacy

Everything stays on your machine, in `PRR_DATA_DIR`: the database of PRs, findings and activity, and clones of the repositories you watch. Code is only sent to Anthropic by Claude Code during a review, under your own Claude account and its terms. Nothing is sent anywhere else. Delete the data directory to remove it all.

## Development

```sh
uv run pr-reviewer                 # API and built dashboard on :8484
cd frontend && npm run dev         # dashboard with hot reload on :5173, proxies /api to :8484
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the project layout, how to work without touching a real install, and pull request guidelines.

## Contributing

Issues and pull requests are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and our [Code of Conduct](CODE_OF_CONDUCT.md) first.

## License

[MIT](LICENSE)
