"""A small JSON-RPC client for the ``/mcp`` endpoint, driven through FastAPI's TestClient."""

from fastapi.testclient import TestClient

PROTOCOL_VERSION = "2025-06-18"


class McpTestClient:
    def __init__(self, http: TestClient, token: str | None, user_id: str | None = None):
        self.http = http
        self.token = token
        self.user_id = user_id
        self._next_id = 0

    def post(self, method: str, params: dict | None = None, token: str | None = ...):
        token = self.token if token is ... else token
        headers = {
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        self._next_id += 1
        body = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if params is not None:
            body["params"] = params
        return self.http.post("/mcp", headers=headers, json=body)

    def rpc(self, method: str, params: dict | None = None) -> dict:
        response = self.post(method, params)
        assert response.status_code == 200, response.text
        payload = response.json()
        assert "error" not in payload, payload
        return payload["result"]

    def list_tools(self) -> dict[str, dict]:
        return {tool["name"]: tool for tool in self.rpc("tools/list")["tools"]}

    def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        return self.rpc("tools/call", {"name": name, "arguments": arguments or {}})
