# Running PR Review Desk on a server

On your own machine, PR Review Desk needs no login: run it and open http://127.0.0.1:8484. This guide is for running it on a server for a team, with sign-in, projects and roles.

## What you need

- A server with Docker, and a domain name for it (for example `reviewer.example.com`).
- An HTTPS reverse proxy in front: Caddy, nginx, Traefik or a cloud load balancer.
- A GitHub account for the service (see [The service's GitHub account](#the-services-github-account)).
- An Anthropic API key, or a Claude login (see [Claude](#claude)).
- At least one sign-in provider: Auth0, Google, GitHub or another OpenID Connect provider.

## 1. Configure

```sh
git clone https://github.com/nishadcptn/pr-review-desk.git
cd pr-review-desk
cp .env.example .env
```

Edit `.env`. At minimum:

| Variable | Value |
| --- | --- |
| `PRR_PUBLIC_URL` | The HTTPS address people will open, e.g. `https://reviewer.example.com` |
| `PRR_AUTH` | `on` |
| `PRR_SECRET_KEY` | Output of `openssl rand -hex 32`. Keep it secret and keep it the same: changing it signs everyone out and disconnects their GitHub accounts. |
| `PRR_ADMIN_EMAILS` | Your email address. Administrators can add everyone else. |
| A provider | See [Sign-in providers](#sign-in-providers) |
| `GH_TOKEN` | The service's GitHub token |
| `PRR_CLAUDE_AUTH`, `ANTHROPIC_API_KEY` | `api_key` and your key |

The server checks the configuration when it starts and stops with a clear message if something is missing.

## 2. Start it

```sh
docker compose up -d
docker compose logs -f
```

This uses the published image, `ghcr.io/nishadcptn/pr-review-desk` (for amd64 and arm64). To build it yourself from this folder, add `--build`.

On first start the container installs Claude Code from npm into the data volume, which takes about a minute. Claude Code isn't open source, so it isn't included in the image. The Docker entrypoint pins the default Claude Code version. Set `CLAUDE_CODE_VERSION` to another exact version or use `PRR_CLAUDE_BIN` to point to an existing executable.

Each published image is scanned for known vulnerabilities and signed with a build provenance attestation. To check that an image was built from this repository:

```sh
gh attestation verify oci://ghcr.io/nishadcptn/pr-review-desk:latest --owner nishadcptn
```

It listens on `127.0.0.1:8484` of the server. Point your reverse proxy at it. With Caddy:

```
reviewer.example.com {
    reverse_proxy 127.0.0.1:8484
}
```

With nginx, pass the original host name, because the dashboard refuses requests for unknown host names:

```nginx
location / {
    proxy_pass http://127.0.0.1:8484;
    proxy_set_header Host $host;
}
```

Open your address, sign in with an email from `PRR_ADMIN_EMAILS`, and you're an administrator.

## 3. Set up projects and people

1. **Projects**: create one per team or product, and add repositories to each.
2. **Users**: add people by email. They sign in with any configured provider using that verified address. Or set `PRR_ALLOWED_EMAIL_DOMAINS=example.com` so anyone at your company can sign in; they get no access until you give them a role.
3. On each project's page, give people a role:

| Role | Can |
| --- | --- |
| Viewer | See pull requests, findings and charts |
| Reviewer | Also decline and restore findings, request reviews |
| Approver | Also post comments and approve pull requests on GitHub |
| Admin | Also change the project's settings, repositories and members |

Administrators can do everything in every project. A project can turn roles off, so that everyone who can sign in may post in it (only administrators can do this).

Every sign-in, comment, approval, decline and change is recorded in the **Audit log**.

## Sign-in providers

Each provider needs a callback URL: `<PRR_PUBLIC_URL>/api/auth/callback/<provider>`. You can enable several; the sign-in page shows a button for each.

### Auth0

Create a **Regular Web Application**. Allowed Callback URLs: `https://reviewer.example.com/api/auth/callback/auth0`. Then set `PRR_AUTH0_DOMAIN` (e.g. `your-tenant.us.auth0.com`), `PRR_AUTH0_CLIENT_ID` and `PRR_AUTH0_CLIENT_SECRET`.

### Google

In Google Cloud Console, create an **OAuth client ID** of type *Web application*. Authorized redirect URI: `https://reviewer.example.com/api/auth/callback/google`. Set `PRR_GOOGLE_CLIENT_ID` and `PRR_GOOGLE_CLIENT_SECRET`.

### GitHub

GitHub sign-in can also let people **post comments and approvals as themselves** instead of from the service's account. Create one of these:

- **A GitHub App (recommended).** It only gets access to the repositories it's installed on.
  - Callback URL: `https://reviewer.example.com/api/auth/callback/github`
  - Turn on *Expire user authorization tokens*.
  - Permissions: Pull requests **read and write**, Contents **read**, and under Account permissions, Email addresses **read**.
  - Install it on your organization, for the repositories you watch.
- **An OAuth App.** Simpler, but posting needs the `repo` scope, which covers every repository the person can access.
  - Callback URL: same as above.

Set `PRR_GITHUB_CLIENT_ID` and `PRR_GITHUB_CLIENT_SECRET`. People who sign in with another provider can connect GitHub on their **Account** page.

### Any other OpenID Connect provider

Okta, Keycloak, Microsoft Entra ID and others: set `PRR_OIDC_ISSUER` (the issuer URL, which serves `/.well-known/openid-configuration`), `PRR_OIDC_CLIENT_ID`, `PRR_OIDC_CLIENT_SECRET`, and optionally `PRR_OIDC_NAME` for the button label. Callback: `.../api/auth/callback/oidc`.

## The service's GitHub account

The service polls GitHub and checks out pull requests with `GH_TOKEN`. It also posts comments and approvals for people who haven't connected their own GitHub account, adding "Posted by <name> with PR Review Desk" to each.

Use a dedicated account (a "bot" or machine user) rather than a person's, and give it a **fine-grained personal access token** with, on the repositories you'll watch:

- Contents: read
- Pull requests: read and write
- Metadata: read

GitHub counts an approval from this account as the bot's approval. If your branch rules need approvals from real people, turn on **Approvals from people's own GitHub accounts** for that project.

## Claude

`PRR_CLAUDE_AUTH` chooses how reviews are paid for:

| Value | Uses |
| --- | --- |
| `api_key` | `ANTHROPIC_API_KEY`. Billed per use. The right choice for a server. |
| `login` | Claude Code's own login (a Claude subscription). |
| `auto` | The login first, then the API key if that fails, for example at a usage limit. |

To use a Claude subscription in Docker, either:

- run `claude setup-token` on any machine where you can open a browser, and set the token it prints as `CLAUDE_CODE_OAUTH_TOKEN` in `.env` (it lasts about a year), or
- log the container in once; the login is kept in the data volume (`/data/claude`), so it survives upgrades:

  ```sh
  docker compose exec -it pr-review-desk claude    # type /login, follow the link, then /exit
  ```

Don't mount your own `~/.claude` credentials into the container: the container and your own `claude` would refresh the same login and sign each other out.

Check that your Claude plan's terms allow it before running reviews for a team on one person's subscription. An API key, or a Claude Team or Enterprise plan, is the safe choice.

Reviews run with the API key are marked **API key** in the dashboard.

## Upgrading and backups

```sh
git pull
docker compose pull
docker compose up -d
```

Release images are tagged with their version (`0.1.2`, `0.1`) as well as `latest`. To stay on one version, set `image: ghcr.io/nishadcptn/pr-review-desk:0.1.2` in `docker-compose.yml`.

The database upgrades itself on start. Everything is in the `pr-reviewer-data` volume: back it up, for example with `docker run --rm -v pr-reviewer_pr-reviewer-data:/data -v "$PWD":/backup alpine tar czf /backup/pr-reviewer.tgz /data`.

## Without Docker

Set the same variables in the environment and run `uv run pr-reviewer` as for a local install, with `gh`, `git` and Claude Code on the `PATH`. Keep `PRR_HOST=127.0.0.1` and put the reverse proxy in front.

### Review provider selection

Set `PRR_REVIEW_PROVIDER` on the server and restart it. Claude remains the default.

| Value | Authentication and configuration |
| --- | --- |
| `claude` | Existing Claude Code login or Anthropic API key. |
| `codex` | OpenAI Responses API and a key in `PRR_OPENAI_API_KEY` or `OPENAI_API_KEY`. The default model is `gpt-5.3-codex`. API access and model availability depend on the API account. A Codex or ChatGPT subscription by itself does not supply an API key. |
| `gemini` | Gemini API key in `PRR_GEMINI_API_KEY` or `GEMINI_API_KEY`. The default model is `gemini-2.5-flash`. |
| `ollama` | A locally installed Ollama model and server in the same network namespace. Set `PRR_PROVIDER_MODEL` to the model name and optionally set `PRR_OLLAMA_PORT` (default `11434`). Use a downloaded local model. |

For Codex, Gemini, and Ollama, `PRR_PROVIDER_MODEL` overrides the adapter's default; a model selected in the dashboard or project takes precedence. Clear any previous Claude-specific model override when switching. These adapters receive the supplied PR metadata and bounded diff plus review instructions. They have no application tools or worktree access. Select a hosted adapter only if you are authorized to share that repository's code with its provider. In Docker, loopback is inside the container network namespace.

### Contextual PR chat

Set `PRR_PR_CHAT=1` and restart to enable chat for users who can request reviews. Answers use the configured review provider, current-commit findings, and bounded patches from the first 20 changed files. The model receives no application tools or worktree access. Enabling chat can consume provider quota and sends repository context to the configured provider, so enable it only for repositories approved for that provider. The application stores up to 25 turns per user and project per PR in SQLite and supplies up to six recent turns for context.

### Review workers and restart recovery

Set `PRR_REVIEW_WORKERS` to an integer from 1 to 8 (default 1). Queued and running review state lives in SQLite. Workers claim jobs transactionally and renew their leases while running. A replacement process waits up to 90 seconds for an interrupted lease to expire, then retries the review at most twice. Use the same concurrency setting for processes sharing a database. A provider error leaves a failed review available for manual retry. After a crash, an interrupted provider call may already have consumed quota before the replacement worker retries.

### Jira Cloud acceptance criteria

The Jira integration is disabled until deployment administrators map dashboard projects to Jira project keys. All dashboard members who can view a mapped project can see its linked acceptance criteria. Use an account restricted to the tickets those members may read.

- `PRR_JIRA_SITE` is the Jira Cloud hostname, such as `example.atlassian.net`.
- `PRR_JIRA_EMAIL` and `PRR_JIRA_API_TOKEN` are the service account email and token.
- `PRR_JIRA_PROJECT_MAP` maps dashboard project IDs to permitted Jira project key prefixes, for example `{"2":["APP","QA"]}`.
- `PRR_JIRA_CRITERIA_FIELD` optionally selects a field such as `customfield_1234`. Otherwise the app reads an **Acceptance criteria** heading in the issue description.

The app reads up to three allowed Jira keys found in a PR title, head branch, or description. Set `PRR_JIRA_AI=1` only when Jira criteria may be sent to the configured AI review provider. The assessment uses a bounded diff and is advisory. It does not execute tests or modify Jira or GitHub.

### Independent finding verification

Set `PRR_REVIEW_VERIFY_PROVIDER` to a configured provider to add a second, tool-free pass. `PRR_REVIEW_VERIFY_MODEL` optionally selects its model. The verifier receives up to 15 draft findings and a diff capped at 45,000 characters. Enable it only when repository context is approved for that provider. A second call may consume extra quota. If verification fails or the diff is too large, all original findings remain. High-severity and security findings always remain available for a human decision.

### AI operation budgets and observability

Set `PRR_AI_DAILY_CALL_LIMIT` to a deployment-wide operation limit that resets at midnight UTC. Zero leaves the budget unlimited. Review, chat, Jira assessment and verification reserve a slot before calling the provider, including failed or interrupted requests. A Claude login-to-key fallback is part of the same logical operation. Administrators can inspect current-day counts, duration and available provider-reported cost at `GET /api/ai-usage`. Cost remains unknown where the provider does not report it. Telemetry excludes prompts, code, credentials, and provider error bodies.


### Runtime upgrades

Update the Claude Code default in `docker-entrypoint.sh` with an exact version and verify its restricted review flags. Docker keeps separately versioned installations on the data volume, so switching versions does not overwrite the previous CLI. Update Docker base tags and index digests together. Advance uv in Docker and CI together, check `uv sync --frozen` and `npm ci`, and run the build, browser suite and container smoke tests.

### Read-only MCP server

The stateless Streamable HTTP endpoint is `POST /mcp`. It is disabled by default. Choose one dashboard project and copy its `mcp_scope` from the authenticated `GET /api/projects` response into `PRR_MCP_PROJECT_SCOPE`. Generate a random token with at least 32 bytes of entropy, set its lowercase SHA-256 digest in `PRR_MCP_TOKEN_SHA256`, and configure the client with the original token as `Authorization: Bearer <token>`. Restart after changing the settings. Use TLS for remote access.

The tools list repositories, pull requests and findings in that project only. Arguments are validated, pages are bounded, and IDs outside the configured scope return no data. This endpoint implements JSON responses without SSE and exposes no write tools.

### Human-approved fix proposals

Set `PRR_FIX_PROPOSALS=1` to enable fix proposals for users with posting permission. In authenticated mode, approval and rollback require the user's linked GitHub token. Preview combines compatible single-line finding suggestions on the verified current commit into a multi-file diff. The app never executes the proposed code or writes to GitHub during preview.

Approval creates a branch named `pr-review-desk/fix-…` on the same repository. Fork PRs, workflow files, symlinks and binary files are excluded. The source branch is not modified. Rollback adds a fast-forward revert commit on the proposal branch and refuses if that branch has moved. Review and test the proposed change before using it in an existing branch.

### GitLab and Bitbucket Cloud repositories

The GitHub integration remains the default. To watch a GitLab.com or Bitbucket Cloud repository, set a service credential with read-only repository and pull/merge-request access and authorize exact repository URLs by dashboard project scope. Use `PRR_GITLAB_TOKEN` for a GitLab read API token and `PRR_BITBUCKET_TOKEN` for a Bitbucket workspace or repository access token. Set `PRR_SCM_PROJECT_MAP` to a JSON object mapping the project's immutable `mcp_scope` from `GET /api/projects` to a list of canonical HTTPS repository URLs. For example:

```json
{"0123456789abcdef0123456789abcdef":["https://gitlab.com/team/tool","https://bitbucket.org/team/tool"]}
```

Restart and add an authorized URL from **Repositories**. The adapters synchronize open requests, confirm closures, display diffs, and run diff-only AI reviews with local finding triage. GitHub-style activity, approval, comment posting, chat, and fix branch creation are unavailable for these providers. Self-hosted GitLab and Bitbucket Data Center are outside the supported scope. Provider API size limits and incomplete diffs can prevent a review. No repository code is cloned or executed for external adapters.
