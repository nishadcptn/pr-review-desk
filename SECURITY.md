# Security

PR Reviewer runs on your machine with your GitHub login and your Claude Code login, so security problems matter. Thanks for helping keep it safe.

## Reporting a vulnerability

Please **don't open a public issue**. Use GitHub's private reporting instead: on this repository, go to **Security → Report a vulnerability**. Include what an attacker can do, the steps to reproduce it, and the version or commit you tested.

You should get a reply within a week. Once a fix is released, you'll be credited in the release notes unless you'd rather not be.

Only the latest release on `main` gets security fixes.

## Security model

What the project is designed to guarantee:

- **Nothing is posted to GitHub without a click.** Comments and approvals are only sent when you press a button in the dashboard.
- **Claude Code reviews read-only.** It runs with `--restricted --tools Read,Grep,Glob`: no shell, no file edits, no web access, no MCP servers. The reviewed repository's own `.claude/` settings and hooks are ignored. The prompt tells Claude to treat the PR's description and code as untrusted data.
- **The dashboard is local-only.** It listens on `127.0.0.1` and has no login. To stop web pages you visit from using it:
  - requests for any host name other than those in `PRR_ALLOWED_HOSTS` are refused (this blocks DNS rebinding), and
  - every request that changes something must carry an `X-PR-Reviewer` header, which other sites can't add (this blocks cross-site request forgery).
- **Review output is rendered safely.** Findings are shown as Markdown without raw HTML.

What is out of scope:

- **Exposing the dashboard on a network.** Anyone who can reach it can post comments and approve PRs as you. If you set `PRR_HOST` to something other than `127.0.0.1`, put it behind your own authentication.
- **Other users and malware on the same machine.** Anything running as you can already use your `gh` and `claude` logins.
- **Prompt injection that changes a review's content.** A malicious PR can try to make Claude miss problems or write misleading findings. You read every finding before it's posted, and Claude can't take any action itself.
