"""Stateless, authenticated MCP tools for reading one configured project."""

import hashlib
import hmac
import json
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import config, db

router = APIRouter()
_PROTOCOL = "2025-06-18"


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    after_id: int = Field(default=0, ge=0, le=2**63 - 1)
    limit: int = Field(default=30, ge=1, le=100)


class PullPage(Page):
    repo_id: int = Field(ge=1, le=2**63 - 1)


class FindingPage(Page):
    pr_id: int = Field(ge=1, le=2**63 - 1)


_TOOLS = {
    "list_repositories": (Page, "List repositories in the configured project."),
    "list_pull_requests": (PullPage, "List pull requests in a repository in the configured project."),
    "list_findings": (FindingPage, "List review findings for a pull request in the configured project."),
}


def _authorize(request: Request) -> None:
    if not config.MCP_PROJECT_SCOPE or not config.MCP_TOKEN_SHA256:
        raise HTTPException(404, "MCP is disabled")
    origin = request.headers.get("origin")
    public = urlsplit(config.PUBLIC_URL)
    if origin and origin != f"{public.scheme}://{public.netloc}":
        raise HTTPException(403, "Origin is not allowed")
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    digest = hashlib.sha256(token.encode()).hexdigest()
    if scheme.lower() != "bearer" or not token or not hmac.compare_digest(digest, config.MCP_TOKEN_SHA256):
        raise HTTPException(401, "MCP bearer token required", headers={"WWW-Authenticate": "Bearer"})


def _result(name: str, arguments: dict) -> dict:
    model, _ = _TOOLS[name]
    page = model.model_validate(arguments)
    project = config.MCP_PROJECT_SCOPE
    if isinstance(page, PullPage):
        rows = db.rows(
            "SELECT p.id, p.number, p.title, p.state, p.review_status, p.head_sha, p.url FROM pull_requests p "
            "JOIN repos r ON r.id = p.repo_id WHERE r.project_id = (SELECT id FROM projects WHERE mcp_scope = ?) AND r.id = ? AND p.id > ? "
            "ORDER BY p.id LIMIT ?", (project, page.repo_id, page.after_id, page.limit + 1),
        )
    elif isinstance(page, FindingPage):
        rows = db.rows(
            "SELECT f.id, f.title, f.severity, f.category, f.path, f.line, f.head_sha, "
            "f.status, substr(f.body, 1, 2000) AS body FROM findings f "
            "JOIN pull_requests p ON p.id = f.pr_id JOIN repos r ON r.id = p.repo_id "
            "WHERE r.project_id = (SELECT id FROM projects WHERE mcp_scope = ?) AND p.id = ? AND f.id > ? ORDER BY f.id LIMIT ?",
            (project, page.pr_id, page.after_id, page.limit + 1),
        )
    else:
        rows = db.rows(
            "SELECT id, full_name, enabled, provider FROM repos WHERE project_id = (SELECT id FROM projects WHERE mcp_scope = ?) AND id > ? ORDER BY id LIMIT ?",
            (project, page.after_id, page.limit + 1),
        )
    items = rows[:page.limit]
    return {"items": items, "next_after_id": items[-1]["id"] if len(rows) > page.limit else None}


def _rpc_error(id, code: int, message: str) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}})


@router.api_route("/mcp", methods=["GET", "DELETE"])
def unsupported(request: Request):
    _authorize(request)
    return Response(status_code=405, headers={"Allow": "POST"})


@router.post("/mcp")
async def rpc(request: Request):
    _authorize(request)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16_384:
            raise HTTPException(413, "MCP request is too large")
        body.extend(chunk)
    try:
        message = json.loads(body)
    except (ValueError, RecursionError):
        return _rpc_error(None, -32700, "Invalid JSON")
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _rpc_error(None, -32600, "Invalid request")
    id = message.get("id")
    if "id" not in message:
        return Response(status_code=202)
    if id is not None and type(id) not in (str, int):
        return _rpc_error(None, -32600, "Invalid request ID")
    method = message["method"]
    params = message.get("params", {})
    if not isinstance(params, dict):
        return _rpc_error(id, -32602, "Invalid parameters")
    if method == "initialize":
        protocol = params.get("protocolVersion")
        result = {
            "protocolVersion": protocol if protocol in ("2025-03-26", _PROTOCOL, "2025-11-25") else _PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "pr-review-desk", "version": "1"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [
            {"name": name, "description": description, "inputSchema": model.model_json_schema(),
             "annotations": {"readOnlyHint": True, "openWorldHint": False}}
            for name, (model, description) in _TOOLS.items()
        ]}
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments", {})
        if not isinstance(name, str) or name not in _TOOLS or not isinstance(args, dict):
            return _rpc_error(id, -32602, "Unknown tool or invalid arguments")
        try:
            output = await run_in_threadpool(_result, name, args)
        except ValidationError:
            return _rpc_error(id, -32602, "Invalid tool arguments")
        result = {"content": [{"type": "text", "text": json.dumps(output)}]}
    else:
        return _rpc_error(id, -32601, "Method not found")
    return JSONResponse({"jsonrpc": "2.0", "id": id, "result": result})
