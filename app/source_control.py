"""Read-only source-control adapters with normalized review snapshots."""

import json
import re
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

from . import config, db, github, review_http

_HOSTS = {"gitlab": "gitlab.com", "bitbucket": "bitbucket.org"}
_SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
_EXTERNAL_SHA = re.compile(r"[a-f0-9]{12,40}")


def normalize_repo(value: str) -> tuple[str, str] | None:
    value = value.strip()
    try:
        url = urlsplit(value) if value.startswith(("https://", "http://")) else None
    except ValueError:
        return None
    if url and url.netloc in _HOSTS.values():
        path = url.path.rstrip("/").removesuffix(".git").removeprefix("/")
        parts = path.split("/")
        provider = next(name for name, host in _HOSTS.items() if host == url.netloc)
        if (
            url.scheme == "https" and not url.query and not url.fragment and 2 <= len(parts) <= 10
            and (provider != "bitbucket" or len(parts) == 2)
            and all(_SEGMENT.fullmatch(part) for part in parts)
        ):
            return provider, f"{url.netloc}/{path}"
        return None
    name = github.normalize_repo(value)
    return ("github", name) if name else None


def allowed(provider: str, name: str, project_id: int) -> bool:
    if provider == "github":
        return True
    try:
        configured = json.loads(config.SCM_PROJECT_MAP or "{}")
        scope = db.row("SELECT mcp_scope FROM projects WHERE id = ?", (project_id,))
        if not scope or not scope["mcp_scope"]:
            return False
        entries = configured.get(scope["mcp_scope"], [])
        return isinstance(entries, list) and f"https://{name}" in entries
    except (ValueError, AttributeError):
        return False


def validate_head(provider: str, value: str) -> bool:
    pattern = r"[a-f0-9]{40}" if provider == "github" else _EXTERNAL_SHA
    return isinstance(value, str) and bool(re.fullmatch(pattern, value))


def _stamp(value: str) -> str:
    return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _snapshot(number, state, title, author, url, created, updated, head, base, *, draft=False, body="") -> dict:
    return {
        "number": int(number), "state": state, "merged": state == "merged", "title": title,
        "user": {"login": author}, "html_url": url,
        "created_at": _stamp(created), "updated_at": _stamp(updated),
        "head": {"ref": head[0], "sha": head[1]}, "base": {"ref": base[0], "sha": base[1]},
        "draft": draft, "body": body,
    }


class GitLab:
    @staticmethod
    def _url(name: str) -> str:
        return f"https://gitlab.com/api/v4/projects/{quote(name.removeprefix('gitlab.com/'), safe='')}"

    @staticmethod
    def _headers() -> dict:
        if not config.GITLAB_TOKEN:
            raise github.GitHubError("No GitLab read token is configured")
        return {"PRIVATE-TOKEN": config.GITLAB_TOKEN}

    def get_repo(self, name: str) -> dict:
        data = review_http.get_json(self._url(name), self._headers())
        if data["path_with_namespace"].casefold() != name.removeprefix("gitlab.com/").casefold():
            raise github.GitHubError("GitLab returned a different project")
        return {"full_name": name}

    def _parse(self, name: str, data: dict) -> dict:
        state = {"opened": "open", "closed": "closed", "merged": "merged"}.get(data["state"], "unknown")
        refs = data.get("diff_refs") or {}
        number = data["iid"]
        return _snapshot(
            number, state, data["title"], (data.get("author") or {}).get("username"),
            f"https://{name}/-/merge_requests/{number}", data["created_at"], data["updated_at"],
            (data["source_branch"], refs.get("head_sha") or data["sha"]),
            (data["target_branch"], refs.get("start_sha") or refs.get("base_sha")),
            draft=bool(data.get("draft", data.get("work_in_progress"))), body=data.get("description") or "",
        )

    def get_pr(self, name: str, number: int) -> dict:
        data = review_http.get_json(f"{self._url(name)}/merge_requests/{number}", self._headers())
        return self._parse(name, data)

    def list_open_prs(self, name: str) -> list[dict]:
        path = f"{self._url(name)}/merge_requests?state=opened&order_by=created_at&sort=asc"
        return [self._parse(name, item) for item in self._pages(path, 100)]

    def _pages(self, url: str, maximum: int) -> list[dict]:
        results = []
        for page in range(1, maximum + 1):
            batch = review_http.get_json_list(f"{url}&per_page=100&page={page}", self._headers())
            if any(not isinstance(item, dict) for item in batch):
                raise github.GitHubError("GitLab returned an invalid page")
            results.extend(batch)
            if len(batch) < 100:
                return results
        raise github.GitHubError("GitLab listing exceeded the page limit")

    def files(self, name: str, number: int) -> list[dict]:
        path = f"{self._url(name)}/merge_requests/{number}/diffs?unidiff=true"
        return [{
            "filename": item["new_path"], "patch": item.get("diff") or "",
            "status": "removed" if item.get("deleted_file") else "added" if item.get("new_file") else "modified",
            "truncated": bool(item.get("too_large") or item.get("collapsed")),
        } for item in self._pages(path, 30)]


class Bitbucket:
    @staticmethod
    def _url(name: str) -> str:
        workspace, slug = name.removeprefix("bitbucket.org/").split("/")
        return f"https://api.bitbucket.org/2.0/repositories/{quote(workspace, safe='')}/{quote(slug, safe='')}"

    @staticmethod
    def _headers() -> dict:
        if not config.BITBUCKET_TOKEN:
            raise github.GitHubError("No Bitbucket read token is configured")
        return {"Authorization": f"Bearer {config.BITBUCKET_TOKEN}"}

    def get_repo(self, name: str) -> dict:
        info = review_http.get_json(self._url(name), self._headers())
        if info["full_name"].casefold() != name.removeprefix("bitbucket.org/").casefold():
            raise github.GitHubError("Bitbucket returned a different repository")
        return {"full_name": name}

    def _parse(self, name: str, data: dict) -> dict:
        state = {"OPEN": "open", "DECLINED": "closed", "SUPERSEDED": "closed", "MERGED": "merged"}.get(
            data["state"], "unknown",
        )
        number = data["id"]
        source, destination = data["source"], data["destination"]
        return _snapshot(
            number, state, data["title"], (data.get("author") or {}).get("nickname"),
            f"https://{name}/pull-requests/{number}", data["created_on"], data["updated_on"],
            (source["branch"]["name"], source["commit"]["hash"]),
            (destination["branch"]["name"], destination["commit"]["hash"]),
            draft=bool(data.get("draft")), body=data.get("description") or "",
        )

    def get_pr(self, name: str, number: int) -> dict:
        data = review_http.get_json(f"{self._url(name)}/pullrequests/{number}", self._headers())
        return self._parse(name, data)

    def list_open_prs(self, name: str) -> list[dict]:
        endpoint = f"{self._url(name)}/pullrequests"
        url = f"{endpoint}?state=OPEN&pagelen=50&sort=created_on"
        result = []
        for _ in range(100):
            page = review_http.get_json(url, self._headers())
            values = page["values"]
            if not isinstance(values, list):
                raise github.GitHubError("Bitbucket returned an invalid page")
            result.extend(self._parse(name, item) for item in values)
            url = page.get("next")
            if not url:
                return result
            if url.split("?", 1)[0] != endpoint:
                raise github.GitHubError("Bitbucket returned an unexpected next page")
        raise github.GitHubError("Bitbucket listing exceeded the page limit")

    def files(self, name: str, number: int) -> list[dict]:
        endpoint = self._url(name)
        diff = review_http.get_text(
            f"{endpoint}/pullrequests/{number}/diff", self._headers(), redirect_prefix=f"{endpoint}/diff/",
        )
        files = []
        for chunk in re.split(r"(?m)(?=^diff --git )", diff):
            if not chunk.startswith("diff --git "):
                continue
            header, _, content = chunk.partition("\n")
            path = re.search(r" b/(.+)$", header)
            hunk = re.search(r"(?m)^@@ ", content)
            marker = re.search(r"(?m)^\+\+\+ b/(.+)$", content)
            old_marker = re.search(r"(?m)^--- a/(.+)$", content)
            renamed = re.search(r"(?m)^rename to (.+)$", content)
            filename = marker or renamed or old_marker or path
            if filename:
                files.append({
                    "filename": filename.group(1),
                    "status": "removed" if content.startswith("deleted file mode ") else
                    "added" if content.startswith("new file mode ") else "renamed" if renamed else "modified",
                    "patch": content[hunk.start():] if hunk else "",
                })
        if diff.strip() and not files:
            raise github.GitHubError("Bitbucket returned an unrecognized diff")
        return files


ADAPTERS = {"github": github, "gitlab": GitLab(), "bitbucket": Bitbucket()}


def external_diff(files: list[dict]) -> str:
    return "\n".join(
        f"diff --git a/{item['filename']} b/{item['filename']}\n"
        f"--- a/{item['filename']}\n+++ b/{item['filename']}\n{item['patch']}"
        for item in files if item["patch"]
    )
