# Contributing

Thanks for your interest in PR Review Desk! Bug reports, ideas and pull requests are all welcome.

## Before you start

- **Bugs and ideas:** open an issue first, so we can agree on the approach before you spend time on code. Small fixes (typos, obvious bugs) can go straight to a pull request.
- **Security problems:** don't open an issue; follow [SECURITY.md](SECURITY.md).
- Remove private repository names, code and tokens from anything you paste into an issue.

## Development setup

You need Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 22+, and logged-in `gh` and `claude` CLIs.

```sh
git clone https://github.com/nishadcptn/pr-review-desk.git
cd pr-review-desk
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

## Frontend browser tests

Run from `frontend/` after `npm ci`:

```sh
npx playwright install chromium
npm run test:e2e
```

The suite builds the dashboard, starts a local preview, and supplies deterministic API responses in Chromium. It needs no GitHub or AI credentials. Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` to use an existing Chromium installation. Failed tests retain traces under `frontend/test-results/`.

## Project layout

| Path | What's there |
| --- | --- |
| `app/main.py` | HTTP API (FastAPI) and the security middleware |
| `app/manage.py` | API for projects, members, users and the audit log |
| `app/access.py` | Roles and permission checks |
| `app/auth.py` | Sign-in providers, sessions and GitHub tokens |
| `app/service.py` | Polling GitHub, the review queue, accepting and declining findings |
| `app/reviewer.py` | The prompt and the headless Claude Code call |
| `app/github.py` | `gh` and `git` calls, diff parsing |
| `app/db.py` | SQLite schema and helpers; new columns go in `ADDED_COLUMNS` so existing databases upgrade |
| `frontend/src/` | React dashboard (Vite, Tailwind) |
| `deploy/` | systemd user service and installer |
| `site/` | The website at nishadcptn.github.io/pr-review-desk, published by `.github/workflows/pages.yml` |
| `docs/images/` | Screenshots used by the README and the website, taken with made-up demo data |
| `bin/pr-review-desk.js`, `package.json` | The `npx pr-review-desk` command: checks gh, Claude Code and uv, then starts the server with uv |
| `bin/service.js` | Background mode for that command: systemd, launchd, or a plain background process |

## Pull requests

1. Keep each pull request to one change, and match the style of the surrounding code.
2. Make sure these pass (CI runs them too):
   ```sh
   uvx ruff@0.17.6 check app
   uv run pytest
   cd frontend && npm run build
   ```
3. Add tests for anything that decides who may do what, and describe how you tested the rest by hand.
4. Update the README if you change behaviour or configuration.

Some rules the project depends on. Pull requests that break them won't be merged:

- Nothing is posted to GitHub unless the user clicks a button.
- Claude Code stays read-only. Don't add tools that run commands, edit files or reach the network.
- Endpoints that change state use POST, PUT, PATCH or DELETE, never GET, so they're covered by the `X-PR-Reviewer` check.
- Every endpoint checks the caller's permission with `access.require(...)` (or scopes its query with `access.scope_ids(...)`), and actions that change something call `access.audit(...)`.
- Database changes must work on existing databases (add columns through `ADDED_COLUMNS`).

## Releasing

Releases are published by the Release workflow: the npm package with npm **Trusted Publishing** (no npm token to store), and the Docker image to `ghcr.io/nishadcptn/pr-review-desk` with the workflow's own GitHub token. The image is only pushed if the vulnerability scan finds no critical issue with an available fix; it's built for amd64 and arm64 and signed with a build provenance attestation.

1. Set the same version in `package.json` and `pyproject.toml`, and merge that to `main`.
2. Tag it: `git tag v0.2.0 && git push origin v0.2.0`.

One-time setup, already done for `pr-review-desk`: npm can only trust a workflow for a package that exists, so the first version was published by hand (`npm login`, then `npm publish --access public`). Then on npmjs.com, package → **Settings** → **Trusted Publisher** → GitHub Actions, with user `nishadcptn`, repository `pr-review-desk` and workflow `release.yml`. Under **Publishing access**, choose *Require two-factor authentication and disallow tokens*.

The first time the image is pushed, GitHub creates the package as **private**: on the repository page, open **Packages → pr-review-desk → Package settings** and set the visibility to **Public**.

To try the npm package before releasing: `npm pack`, then `npx ./pr-review-desk-<version>.tgz`.

## License

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
