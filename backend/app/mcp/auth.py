"""Verifies the Clerk OAuth access tokens Agents send to ``/mcp``.

Clerk issues access tokens in two formats, chosen in the Clerk dashboard:

- JWT (RFC 9068, header ``typ: at+jwt``): checked locally against the instance JWKS,
  issuer, expiry and, when ``verify_audience`` is on, that the audience names this
  server. Browser session tokens are kept out: a JWT is taken as an access token when
  its ``typ`` says ``at+jwt`` (any case, or ``application/at+jwt``), or, if the
  ``typ`` is missing or plain ``JWT``, when it names an OAuth client (``client_id``)
  and carries no session id (``sid``), which every Clerk session token has. A token
  with a ``sid`` is always refused. Unlike session tokens, ``nbf`` is not required:
  RFC 9068 doesn't list it and Clerk's access tokens may leave it out.
  A revoked JWT stays valid until it expires (Clerk: up to a day); choose opaque
  tokens in the Clerk dashboard so a revoked Agent Connection is refused at once.
- Opaque (``oat_...``): checked by Clerk's Backend API with the Clerk secret key, which
  also reports revocation at once.

A token that is not valid gives ``None``, which the MCP SDK answers with a 401
challenge. When Clerk itself cannot answer, ``VerifierUnavailableError`` is raised
instead, so Agents get a server error and keep their tokens. Tokens are never logged.
"""

import logging

import anyio.to_thread
import httpx
import jwt
from jwt import PyJWKClientConnectionError, PyJWKClientError, PyJWTError
from mcp.server.auth.provider import AccessToken

import app.core.auth as web_auth

logger = logging.getLogger(__name__)

_ACCESS_TOKEN_TYPES = {"at+jwt", "application/at+jwt"}
_OPAQUE_PREFIX = "oat_"
_CLERK_TIMEOUT_SECONDS = 5


class VerifierUnavailableError(RuntimeError):
    """Clerk could not be reached to verify a token."""


class ClerkOAuthVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        resource_url: str,
        verify_audience: bool,
        clerk_secret_key: str,
        clerk_api_url: str,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._issuer = issuer
        self._resource_url = resource_url
        self._verify_audience = verify_audience
        self._clerk_secret_key = clerk_secret_key
        self._verify_url = f"{clerk_api_url.rstrip('/')}/v1/oauth_applications/access_tokens/verify"
        self._http_transport = http_transport

    async def verify_token(self, token: str) -> AccessToken | None:
        if token.startswith(_OPAQUE_PREFIX):
            return await self._verify_opaque(token)
        return await self._verify_jwt(token)

    async def _verify_jwt(self, token: str) -> AccessToken | None:
        try:
            typ = jwt.get_unverified_header(token).get("typ")
            signing_key = await anyio.to_thread.run_sync(
                web_auth.jwks_client.get_signing_key_from_jwt, token
            )
        except PyJWKClientConnectionError as e:
            raise VerifierUnavailableError("Clerk JWKS unreachable") from e
        except (PyJWKClientError, PyJWTError):
            return _refused("malformed or unknown key")

        options = {"require": ["exp", "iat", "iss", "sub"]}
        if not self._verify_audience:
            options["verify_aud"] = False
        try:
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=self._issuer,
                audience=self._resource_url if self._verify_audience else None,
                leeway=5,
                options=options,
            )
        except PyJWTError as e:
            return _refused(type(e).__name__)
        if not _is_access_token(typ, claims):
            return _refused("not an OAuth access token")

        scopes = claims.get("scope")
        return AccessToken(
            token=token,
            client_id=claims.get("client_id") or "",
            scopes=scopes.split() if isinstance(scopes, str) else list(claims.get("scp") or []),
            expires_at=claims["exp"],
            resource=self._resource_url,
            subject=claims["sub"],
            claims={"iss": claims["iss"], "sub": claims["sub"]},
        )

    async def _verify_opaque(self, token: str) -> AccessToken | None:
        if not self._clerk_secret_key:
            return _refused("opaque token but CLERK_SECRET_KEY is not set")
        try:
            async with httpx.AsyncClient(
                transport=self._http_transport, timeout=_CLERK_TIMEOUT_SECONDS
            ) as client:
                response = await client.post(
                    self._verify_url,
                    headers={"Authorization": f"Bearer {self._clerk_secret_key}"},
                    json={"access_token": token},
                )
        except httpx.HTTPError as e:
            raise VerifierUnavailableError("Clerk Backend API unreachable") from e

        if response.status_code == 429 or response.status_code >= 500:
            raise VerifierUnavailableError(f"Clerk Backend API answered {response.status_code}")
        if response.status_code != 200:
            return _refused(f"Clerk answered {response.status_code}")

        body = response.json()
        if body.get("revoked") or body.get("expired"):
            return _refused("revoked or expired")
        subject = body.get("subject")
        if not isinstance(subject, str) or not subject:
            return _refused("no subject")
        audience = body.get("aud") or []
        if isinstance(audience, str):
            audience = [audience]
        if self._verify_audience and self._resource_url not in audience:
            return _refused("wrong audience")

        return AccessToken(
            token=token,
            client_id=body.get("client_id") or "",
            scopes=list(body.get("scopes") or []),
            expires_at=body.get("expiration"),
            resource=self._resource_url,
            subject=subject,
            claims={"iss": self._issuer, "sub": subject},
        )


def _is_access_token(typ: object, claims: dict) -> bool:
    if claims.get("sid") is not None:
        return False
    if isinstance(typ, str) and typ.lower() in _ACCESS_TOKEN_TYPES:
        return True
    untyped = typ is None or (isinstance(typ, str) and typ.lower() == "jwt")
    return untyped and isinstance(claims.get("client_id"), str) and bool(claims["client_id"])


def _refused(reason: str) -> None:
    logger.warning("Refused OAuth access token: %s", reason)
