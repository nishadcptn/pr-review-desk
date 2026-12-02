## What this changes

<!-- What and why, in a few sentences. Link the issue if there is one. -->

## How I tested it

<!-- e.g. ran it against a test repository, reviewed a PR, posted a comment -->

## Checklist

- [ ] `uvx ruff check app` and `npm run build` (in `frontend/`) pass
- [ ] Nothing new is posted to GitHub without the user clicking a button
- [ ] Claude Code still runs read-only (`--restricted --tools Read,Grep,Glob`)
- [ ] Any new endpoint that changes state is a POST/PUT/PATCH/DELETE (so it needs the `X-PR-Reviewer` header)
- [ ] README updated if behaviour or configuration changed
