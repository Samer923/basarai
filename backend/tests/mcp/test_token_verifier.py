"""The /mcp token verifier accepts Clerk OAuth access tokens and nothing else."""

import json
import logging
import time

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.mcp.auth import ClerkOAuthVerifier, VerifierUnavailableError
from tests.mcp.conftest import CLERK_SUB

pytestmark = pytest.mark.asyncio

RESOURCE = "https://basar.example.com/mcp"
ISSUER = "https://clerk.example.com"


def _verifier(handler=None, verify_audience=True, secret_key="sk_test_123"):
    transport = httpx.MockTransport(handler or (lambda _r: httpx.Response(500)))
    return ClerkOAuthVerifier(
        issuer=ISSUER,
        resource_url=RESOURCE,
        verify_audience=verify_audience,
        clerk_secret_key=secret_key,
        clerk_api_url="https://api.clerk.example.com",
        http_transport=transport,
    )


async def test_jwt_access_token_is_accepted_with_its_subject_and_scopes(make_access_token):
    token = make_access_token(aud=RESOURCE)

    access = await _verifier().verify_token(token)

    assert access.subject == CLERK_SUB
    assert access.client_id == "client_agent"
    assert access.scopes == ["profile", "email"]
    assert access.resource == RESOURCE
    assert access.expires_at > time.time()


async def test_jwt_access_token_audience_may_be_a_list(make_access_token):
    token = make_access_token(aud=["https://other.example.com", RESOURCE])

    assert (await _verifier().verify_token(token)).subject == CLERK_SUB


@pytest.mark.parametrize(
    "overrides",
    [
        # a browser session token: typ JWT, a session id, no OAuth client
        {"typ": "JWT", "sid": "sess_123", "azp": "http://localhost:3000", "client_id": None},
        # a session token that somehow names a client is still a session token
        {"typ": "JWT", "sid": "sess_123"},
        # typ JWT and no OAuth client: not an access token
        {"typ": "JWT", "client_id": None},
        {"aud": "https://other.example.com/mcp"},
        {"aud": None},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 60},
        {"sub": None},
    ],
    ids=["session-token", "session-token-with-client", "jwt-without-client", "wrong-audience", "no-audience", "wrong-issuer", "expired", "no-subject"],
)
async def test_jwt_that_is_not_an_access_token_for_this_server_is_refused(
    make_access_token, overrides
):
    token = make_access_token(**{"aud": RESOURCE, **overrides})

    assert await _verifier().verify_token(token) is None


@pytest.mark.parametrize("typ", ["application/at+jwt", "AT+JWT", None, "JWT"])
async def test_jwt_access_token_is_accepted_whatever_its_typ_spelling(make_access_token, typ):
    """RFC 9068 tokens may say at+jwt in any case, the long media type, or (some
    issuers) leave typ out; the OAuth claims (client_id, no session id) still tell."""
    token = make_access_token(typ=typ, aud=RESOURCE)

    assert (await _verifier().verify_token(token)).subject == CLERK_SUB


async def test_jwt_signed_by_another_key_is_refused(make_access_token):
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    assert await _verifier().verify_token(make_access_token(aud=RESOURCE, key=other_key)) is None


async def test_audience_is_not_checked_when_turned_off(make_access_token):
    token = make_access_token(aud=None)

    access = await _verifier(verify_audience=False).verify_token(token)

    assert access.subject == CLERK_SUB


async def test_garbage_is_refused(signing_key):
    assert await _verifier().verify_token("not-a-token") is None


def _clerk_verify(body: dict, status: int = 200, seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=body)

    return handler


def _opaque_body(**overrides):
    body = {
        "object": "clerk_idp_oauth_access_token",
        "id": "oat_abc",
        "client_id": "client_agent",
        "subject": CLERK_SUB,
        "scopes": ["profile", "email"],
        "aud": [RESOURCE],
        "revoked": False,
        "expired": False,
        "expiration": int(time.time()) + 3600,
    }
    body.update(overrides)
    return body


async def test_opaque_token_is_verified_with_clerk_using_the_secret_key():
    seen = []

    access = await _verifier(_clerk_verify(_opaque_body(), seen=seen)).verify_token("oat_abc")

    assert access.subject == CLERK_SUB
    assert access.scopes == ["profile", "email"]
    request = seen[0]
    assert str(request.url) == (
        "https://api.clerk.example.com/v1/oauth_applications/access_tokens/verify"
    )
    assert request.headers["Authorization"] == "Bearer sk_test_123"
    assert json.loads(request.content) == {"access_token": "oat_abc"}


@pytest.mark.parametrize(
    "overrides",
    [{"revoked": True}, {"expired": True}, {"aud": ["https://other.example.com"]}, {"aud": []}],
    ids=["revoked", "expired", "wrong-audience", "no-audience"],
)
async def test_opaque_token_clerk_does_not_vouch_for_is_refused(overrides):
    handler = _clerk_verify(_opaque_body(**overrides))

    assert await _verifier(handler).verify_token("oat_abc") is None


async def test_opaque_token_clerk_does_not_know_is_refused():
    handler = _clerk_verify({"errors": [{"code": "resource_not_found"}]}, status=404)

    assert await _verifier(handler).verify_token("oat_unknown") is None


async def test_opaque_token_is_refused_without_a_clerk_secret_key():
    assert await _verifier(_clerk_verify(_opaque_body()), secret_key="").verify_token("oat_abc") is None


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_clerk_outage_is_an_error_not_a_refusal(status):
    handler = _clerk_verify({}, status=status)

    with pytest.raises(VerifierUnavailableError):
        await _verifier(handler).verify_token("oat_abc")


async def test_clerk_unreachable_is_an_error_not_a_refusal():
    def handler(request):
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(VerifierUnavailableError):
        await _verifier(handler).verify_token("oat_abc")


async def test_refusals_never_log_the_token(make_access_token, caplog):
    caplog.set_level(logging.DEBUG)
    session_token = make_access_token(typ="JWT", aud=RESOURCE)

    await _verifier().verify_token(session_token)
    await _verifier(_clerk_verify(_opaque_body(revoked=True))).verify_token("oat_secret_value")

    assert session_token not in caplog.text
    assert "oat_secret_value" not in caplog.text
