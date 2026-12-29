"""Fixtures for MCP tests: signed Clerk OAuth access tokens and an MCP client.

A test that calls a tool through the real ``/mcp`` endpoint looks like::

    def test_something(mcp, db):
        brand = db.seed("brands", owner_user_id=mcp.user_id, name="Coffee Co")
        result = mcp.call_tool("list_brands")
        assert result["structuredContent"] == ...

``db`` is the in-memory Supabase stand-in every service call sees, and the
profile of ``mcp.user_id`` already exists in it.
"""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import app.core.auth as auth_mod
import app.mcp.context as mcp_context
from app.config import settings
from app.main import app
from tests.fake_supabase import FakeSupabaseClient
from tests.mcp.client import McpTestClient

CLERK_SUB = "user_2agentTEST"


@pytest.fixture
def signing_key(monkeypatch):
    """The private key the (patched) Clerk JWKS vouches for."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class FakeSigningKey:
        def __init__(self):
            self.key = key.public_key()

    monkeypatch.setattr(
        auth_mod.jwks_client, "get_signing_key_from_jwt", lambda _token: FakeSigningKey()
    )
    return key


@pytest.fixture
def make_access_token(signing_key):
    """Build a Clerk JWT OAuth access token; pass a claim as None to drop it."""

    def make(typ="at+jwt", key=None, **overrides):
        now = int(time.time())
        payload = {
            "iss": settings.CLERK_ISSUER,
            "sub": CLERK_SUB,
            "aud": settings.MCP_RESOURCE_URL,
            "client_id": "client_agent",
            "scope": "profile email",
            "jti": "oat_jwt_id",
            "iat": now,
            "exp": now + 3600,
        }
        for name, value in overrides.items():
            if value is None:
                payload.pop(name, None)
            else:
                payload[name] = value
        # typ=None leaves the header without a typ.
        return jwt.encode(payload, key or signing_key, algorithm="RS256", headers={"typ": typ})

    return make


@pytest.fixture
def db(monkeypatch):
    fake = FakeSupabaseClient()
    monkeypatch.setattr(auth_mod, "get_service_client", lambda: fake)
    monkeypatch.setattr(mcp_context, "get_service_client", lambda: fake)
    return fake


@pytest.fixture
def mcp(db, make_access_token):
    """An MCP client signed in as the User whose profile is ``CLERK_SUB``."""
    profile = db.seed("profiles", clerk_user_id=CLERK_SUB)
    with TestClient(app) as http:
        yield McpTestClient(http, token=make_access_token(), user_id=profile["user_id"])
