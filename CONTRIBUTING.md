# Contributing

Thanks for your interest in PR Reviewer! Bug reports, ideas and pull requests are all welcome.

## Before you start

- **Bugs and ideas:** open an issue first, so we can agree on the approach before you spend time on code. Small fixes (typos, obvious bugs) can go straight to a pull request.
- **Security problems:** don't open an issue; follow [SECURITY.md](SECURITY.md).
- Remove private repository names, code and tokens from anything you paste into an issue.

## Development setup

You need Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 22+, and logged-in `gh` and `claude` CLIs.

```sh
git clone https://github.com/nishadcptn/pr-reviewer.git
cd pr-reviewer
uv sync
(cd frontend && npm ci)

# Use a separate data directory and port so you don't touch a running install.
PRR_DATA_DIR=./data-dev PRR_PORT=8485 uv run pr-reviewer

# In another terminal: the dashboard with hot reload on http://localhost:5173.
# Point its /api proxy at port 8485 in frontend/vite.config.ts while developing.
cd frontend && npm run dev
```

Tip: watch a small test repository of your own, so reviews are quick and nothing you try reaches a real project.

To work on the dashboard without GitHub or Claude, point the CLIs at a command that always fails. The dashboard still loads, but polling, reviews and posting will fail:

```sh
PRR_DATA_DIR=./data-dev PRR_PORT=8485 PRR_GH_BIN=/bin/false PRR_CLAUDE_BIN=/bin/false uv run pr-reviewer
```

## Project layout

| Path | What's there |
| --- | --- |
| `app/main.py` | HTTP API (FastAPI) and the security middleware |
| `app/service.py` | Polling GitHub, the review queue, accepting and declining findings |
| `app/reviewer.py` | The prompt and the headless Claude Code call |
| `app/github.py` | `gh` and `git` calls, diff parsing |
| `app/db.py` | SQLite schema and helpers; new columns go in `ADDED_COLUMNS` so existing databases upgrade |
| `frontend/src/` | React dashboard (Vite, Tailwind) |
| `deploy/` | systemd user service and installer |

## Pull requests

1. Keep each pull request to one change, and match the style of the surrounding code.
2. Make sure these pass (CI runs them too):
   ```sh
   uvx ruff check app
   cd frontend && npm run build
   ```
3. Describe how you tested it. There's no automated test suite yet, so say what you ran by hand. Tests are a very welcome contribution.
4. Update the README if you change behaviour or configuration.

Some rules the project depends on. Pull requests that break them won't be merged:

- Nothing is posted to GitHub unless the user clicks a button.
- Claude Code stays read-only. Don't add tools that run commands, edit files or reach the network.
- Endpoints that change state use POST, PUT, PATCH or DELETE, never GET, so they're covered by the `X-PR-Reviewer` check.
- Database changes must work on existing databases (add columns through `ADDED_COLUMNS`).

## License

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
