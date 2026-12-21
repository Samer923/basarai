"""The /mcp endpoint: who gets in, and how an Agent is told where to sign in."""

import logging

from fastapi.testclient import TestClient
from jwt import PyJWKClientConnectionError

import app.core.auth as auth_mod
from app.config import settings
from app.main import app
from tests.mcp.client import McpTestClient

PRM_PATH = "/.well-known/oauth-protected-resource/mcp"


def _anonymous(http, token=None):
    return McpTestClient(http, token=token)


def test_request_without_token_is_told_where_to_sign_in(db):
    with TestClient(app) as http:
        response = _anonymous(http).post("tools/list")

    assert response.status_code == 401
    challenge = response.headers["WWW-Authenticate"]
    assert challenge.startswith("Bearer ")
    assert 'resource_metadata="http://localhost:3000/.well-known/oauth-protected-resource/mcp"' in challenge


def test_request_with_invalid_token_gets_401(db, make_access_token):
    with TestClient(app) as http:
        response = _anonymous(http, token=make_access_token(typ="JWT", sid="sess_123")).post("tools/list")

    assert response.status_code == 401
    assert 'error="invalid_token"' in response.headers["WWW-Authenticate"]


def test_protected_resource_metadata_points_to_clerk(db):
    with TestClient(app) as http:
        response = http.get(PRM_PATH)

    assert response.status_code == 200
    metadata = response.json()
    assert metadata["resource"] == settings.MCP_RESOURCE_URL
    assert metadata["authorization_servers"] == [settings.CLERK_ISSUER]


def test_valid_access_token_is_accepted(mcp):
    result = mcp.rpc(
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test-agent", "version": "1"},
        },
    )

    assert result["serverInfo"]["name"] == "basar"


def test_first_agent_sign_in_creates_the_profile(db, make_access_token):
    with TestClient(app) as http:
        result = McpTestClient(http, token=make_access_token(sub="user_new")).call_tool(
            "list_brands"
        )

    assert result["isError"] is False
    assert [p["clerk_user_id"] for p in db.rows("profiles")] == ["user_new"]


def test_browser_session_routes_still_refuse_oauth_access_tokens(db, make_access_token):
    with TestClient(app) as http:
        response = http.get(
            "/brands", headers={"Authorization": f"Bearer {make_access_token()}"}
        )

    assert response.status_code == 401


def test_logs_carry_no_token(mcp, caplog, make_access_token):
    caplog.set_level(logging.DEBUG)
    refused = make_access_token(typ="JWT")

    mcp.call_tool("list_brands")
    mcp.post("tools/list", token=refused)

    assert mcp.token not in caplog.text
    assert refused not in caplog.text


def test_other_paths_keep_the_api_json_404(client):
    response = client.get("/no-such-route")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_clerk_outage_is_a_server_error_so_agents_keep_their_tokens(
    db, make_access_token, monkeypatch
):
    token = make_access_token()

    def unreachable(_token):
        raise PyJWKClientConnectionError("JWKS down")

    monkeypatch.setattr(auth_mod.jwks_client, "get_signing_key_from_jwt", unreachable)
    with TestClient(app, raise_server_exceptions=False) as http:
        response = _anonymous(http, token=token).post("tools/list")

    assert response.status_code == 500
    assert "WWW-Authenticate" not in response.headers
