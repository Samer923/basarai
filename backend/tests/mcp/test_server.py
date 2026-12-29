"""How the MCP server is set up: startup warnings and which Hosts it answers."""

import logging

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.mcp.server import build_mcp_server, transport_security
from tests.mcp.client import McpTestClient


def test_startup_warns_when_the_audience_check_is_off(monkeypatch, caplog):
    monkeypatch.setattr(settings, "MCP_VERIFY_AUDIENCE", False)

    with caplog.at_level(logging.WARNING, logger="app.mcp.server"):
        build_mcp_server()

    assert any("MCP_VERIFY_AUDIENCE" in r.getMessage() for r in caplog.records)


def test_startup_is_quiet_when_the_audience_check_is_on(monkeypatch, caplog):
    monkeypatch.setattr(settings, "MCP_VERIFY_AUDIENCE", True)

    with caplog.at_level(logging.WARNING, logger="app.mcp.server"):
        build_mcp_server()

    assert not any("MCP_VERIFY_AUDIENCE" in r.getMessage() for r in caplog.records)


def test_public_host_of_the_resource_url_is_allowed(monkeypatch):
    monkeypatch.setattr(settings, "MCP_RESOURCE_URL", "https://basar.example.com/mcp")

    security = transport_security()

    assert security.enable_dns_rebinding_protection is True
    assert "basar.example.com" in security.allowed_hosts
    assert "https://basar.example.com" in security.allowed_origins


def test_request_for_an_unknown_host_is_refused(mcp):
    response = mcp.http.post(
        "/mcp",
        headers={
            "Host": "evil.example.com",
            "Authorization": f"Bearer {mcp.token}",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )

    assert response.status_code == 421


def test_request_from_an_unknown_origin_is_refused(mcp):
    response = mcp.http.post(
        "/mcp",
        headers={
            "Origin": "https://evil.example.com",
            "Authorization": f"Bearer {mcp.token}",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )

    assert response.status_code == 403


def test_request_through_the_local_proxy_is_answered(db, make_access_token):
    db.seed("profiles", clerk_user_id="user_2agentTEST")
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:
        response = McpTestClient(http, token=make_access_token()).post("tools/list")

    assert response.status_code == 200
