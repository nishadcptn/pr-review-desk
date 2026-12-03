# Security

PR Review Desk is self-hosted and uses the source-control, model, and identity credentials configured for the deployment.

## Reporting a vulnerability

Please **don't open a public issue**. Use GitHub's private reporting instead: on this repository, go to **Security → Report a vulnerability**. Include what an attacker can do, the steps to reproduce it, and the version or commit you tested.

You should get a reply within a week. Once a fix is released, you'll be credited in the release notes unless you'd rather not be.

Only the latest release on `main` gets security fixes.

## Security model

What the project is designed to guarantee:

- **GitHub writes require human approval.** Comments and approvals require the relevant project permission. Opt-in fix previews are read-only. Applying an approved preview writes to a separate branch, checks the PR snapshot, and preserves the source branch. Rollback uses a fast-forward revert and checks the proposal branch head. With dashboard authentication enabled, branch writes require the approver’s linked GitHub token.
- **MCP has separate authentication.** The endpoint is disabled by default. It matches a bearer-token digest, checks the request origin when supplied, and serves bounded, read-only results for one configured project. Use TLS for remote clients.
- **External services are deployment choices.** GitHub, GitLab.com, Bitbucket Cloud, Jira Cloud, identity providers, and AI providers receive the data described in the [privacy policy](README.md#data-and-privacy). Authorize repository and Jira access per project and use read-only credentials for the read-only integrations. Jira-to-AI assessment requires its own opt-in.
- **Claude Code reviews read-only.** It runs with `--restricted --tools Read,Grep,Glob`: no shell, no file edits, no web access, no MCP servers. The reviewed repository's own `.claude/` settings and hooks are ignored. The prompt tells Claude to treat the PR's description and code as untrusted data.
- **Login off means local only.** With `PRR_AUTH=off` there is no login, and the server refuses to listen on a network address unless `PRR_ALLOW_UNAUTHENTICATED_NETWORK=1` says another proxy handles authentication.
- **With login on,** the dashboard checks project permissions on the server. Sign-in uses the authorization code flow with PKCE, state and nonce; sessions are random tokens in HttpOnly, SameSite=Lax cookies (Secure over HTTPS), stored only as hashes. GitHub tokens are encrypted with `PRR_SECRET_KEY`. Actions are recorded in an audit log.
- **Other web pages can't use the dashboard.**
  - requests for any host name other than those in `PRR_ALLOWED_HOSTS` are refused (this blocks DNS rebinding), and
  - each state-changing dashboard API request must carry an `X-PR-Reviewer` header, which other sites can't add (this blocks cross-site request forgery).
- **Review output is rendered safely.** Findings are shown as Markdown without raw HTML.

What is out of scope:

- **Exposing the dashboard with login off.** Anyone who can reach the dashboard can use its configured GitHub write permissions, including fix proposals when enabled. Turn login on for anything but your own machine.
- **Mistakes by administrators and approvers.** Roles control who can post; they can't stop someone with the right role from posting something wrong.
- **Other users and malware on the same machine.** Anything running as you can already use your `gh` and `claude` logins.
- **Prompt injection that changes a review's content.** A malicious PR can try to make Claude miss problems or write misleading findings. Review findings and proposed patches before approving a write. Provider output is untrusted and can be wrong.
