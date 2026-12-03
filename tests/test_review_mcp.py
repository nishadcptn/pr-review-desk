import hashlib
import json

from app import config, db
from tests.conftest import make_pr, make_project


def test_mcp_requires_token_validates_input_and_scopes_reads(client, monkeypatch, auth_on):
    project = make_project("MCP scope")
    other = make_project("Private")
    allowed = make_pr(project, "example/allowed")
    secret = make_pr(other, "example/private")
    db.init()
    scope = db.row("SELECT mcp_scope FROM projects WHERE id = ?", (project,))["mcp_scope"]
    monkeypatch.setattr(config, "MCP_PROJECT_SCOPE", scope)
    token = "test-client-token"
    monkeypatch.setattr(config, "MCP_TOKEN_SHA256", hashlib.sha256(token.encode()).hexdigest())
    headers = {"Authorization": f"Bearer {token}"}

    def rpc(method, params=None, request_headers=headers):
        return client.post("/mcp", headers=request_headers, json={
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
        })

    assert rpc("tools/list", request_headers={}).status_code == 401
    assert rpc("ping", request_headers={**headers, "Origin": "https://example.net"}).status_code == 403
    assert rpc("initialize").json()["result"]["capabilities"] == {"tools": {}}
    tools = rpc("tools/list").json()["result"]["tools"]
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools)

    def call(name, arguments):
        return rpc("tools/call", {"name": name, "arguments": arguments}).json()

    def items(name, args):
        response = call(name, args)
        return json.loads(response["result"]["content"][0]["text"])["items"]

    assert [row["id"] for row in items("list_pull_requests", {"repo_id": allowed["repo_id"]})] == [allowed["pr_id"]]
    assert items("list_findings", {"pr_id": secret["pr_id"]}) == []
    assert items("list_repositories", {})[0]["id"] == allowed["repo_id"]
    assert call("list_repositories", {"limit": 101})["error"]["code"] == -32602
    assert call("delete_repository", {})["error"]["code"] == -32602
    assert client.get("/mcp", headers=headers).status_code == 405
