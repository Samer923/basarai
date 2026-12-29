"""Builds the MCP server and mounts it on the FastAPI app."""

import importlib
import logging
import pkgutil
import time
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import pydantic
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, InputRequiredResult
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

import app.mcp.tools as tools_package
from app.config import settings
from app.mcp.auth import ClerkOAuthVerifier
from app.mcp.context import service_error_result, validation_error
from app.services.errors import InternalError, ServiceError

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"
METADATA_PATH = "/.well-known/oauth-protected-resource/{rest:path}"

_INSTRUCTIONS = (
    "Basar creates on-brand images and videos for the signed-in User's Brands. "
    "Start with list_brands to find the Brand to work with. Images start with "
    "start_generation; videos (with sound, paid on the Brand's Gemini key) with "
    "generate_video. Both return at once: fetch the result with get_generation."
)


# Hosts the backend is reached on besides the public one: the Next.js proxy in the
# same container forwards to 127.0.0.1/localhost, and "testserver" is TestClient's.
_LOCAL_HOSTS = ["127.0.0.1:*", "localhost:*", "[::1]:*", "testserver"]
_LOCAL_ORIGINS = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]


def transport_security() -> TransportSecuritySettings:
    """DNS-rebinding protection: answer only the public Host of MCP_RESOURCE_URL and local ones."""
    public = urlsplit(settings.MCP_RESOURCE_URL)
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[public.netloc, *_LOCAL_HOSTS],
        allowed_origins=[f"{public.scheme}://{public.netloc}", *_LOCAL_ORIGINS],
    )


class BasarMCPServer(MCPServer):
    """An MCPServer whose tool calls are logged and whose refusals carry stable error codes.

    Tools raise ``ServiceError`` for a refused operation. Every call gets a request
    id; a refusal, bad arguments (VALIDATION_ERROR naming them) or a crash
    (INTERNAL_ERROR, no details) comes back as an error result shaped like the web
    API's errors. Each call is logged with safe metadata only: request id, tool,
    Clerk user id, outcome, error code and duration; never arguments or tokens.
    """

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context | None = None
    ) -> CallToolResult | InputRequiredResult:
        request_id = str(uuid4())
        started = time.monotonic()
        try:
            result = await super().call_tool(name, arguments, context)
        except ToolError as exc:
            error = _service_error_of(exc, name, request_id)
            if error is None:
                _log_call(request_id, name, started, outcome="error")
                raise
            _log_call(request_id, name, started, outcome="error", code=error.code)
            return service_error_result(error, request_id)
        outcome = "error" if getattr(result, "is_error", False) else "ok"
        _log_call(request_id, name, started, outcome=outcome)
        return result


def _log_call(
    request_id: str, tool: str, started: float, *, outcome: str, code: str | None = None
) -> None:
    access = get_access_token()
    logger.info(
        "mcp tool call request_id=%s tool=%s user=%s outcome=%s code=%s duration_ms=%d",
        request_id,
        tool,
        access.subject if access else None,
        outcome,
        code,
        (time.monotonic() - started) * 1000,
    )


def _service_error_of(exc: ToolError, tool: str, request_id: str) -> ServiceError | None:
    """The ServiceError to report for a failed tool call, or None to let the SDK report it."""
    cause = exc.__cause__
    if isinstance(cause, ServiceError):
        return cause
    if isinstance(exc, UnexpectedToolError):
        # Only the type: an exception message could hold a secret.
        logger.error(
            "mcp tool crashed request_id=%s tool=%s error_type=%s",
            request_id, tool, type(cause).__name__,
        )
        return InternalError("INTERNAL_ERROR", "Something went wrong. Please try again.")
    if isinstance(cause, pydantic.ValidationError):
        return validation_error(cause)
    return None


def build_mcp_server() -> MCPServer:
    if not settings.MCP_VERIFY_AUDIENCE:
        logger.warning(
            "MCP_VERIFY_AUDIENCE is off: /mcp accepts Clerk access tokens issued for any "
            "resource. Use this only for local experiments."
        )
    server = BasarMCPServer(
        name="basar",
        instructions=_INSTRUCTIONS,
        token_verifier=ClerkOAuthVerifier(
            issuer=settings.CLERK_ISSUER,
            resource_url=settings.MCP_RESOURCE_URL,
            verify_audience=settings.MCP_VERIFY_AUDIENCE,
            clerk_secret_key=settings.CLERK_SECRET_KEY,
            clerk_api_url=settings.CLERK_API_URL,
        ),
        auth=AuthSettings(
            issuer_url=settings.CLERK_ISSUER,
            resource_server_url=settings.MCP_RESOURCE_URL,
            # The verifier checks the audience itself (see MCP_VERIFY_AUDIENCE).
            validate_token_resource=False,
        ),
    )
    for module_info in pkgutil.iter_modules(tools_package.__path__):
        module = importlib.import_module(f"{tools_package.__name__}.{module_info.name}")
        register = getattr(module, "register", None)
        if register is not None:
            register(server)
    return server


class _McpApp:
    """ASGI app that forwards to the MCP Starlette app built for the running lifespan.

    The SDK's session manager can run only once per server, so a fresh server is
    built on every app startup (tests start the app many times).
    """

    def __init__(self):
        self._app: Starlette | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._app is None:
            response = JSONResponse({"detail": "MCP server not started"}, status_code=503)
            await response(scope, receive, send)
            return
        await self._app(scope, receive, send)

    @asynccontextmanager
    async def running(self):
        server = build_mcp_server()
        self._app = server.streamable_http_app(
            streamable_http_path=MCP_PATH,
            # Each request stands alone and answers with plain JSON: survives
            # restarts and the Next.js proxy, which would buffer SSE.
            stateless_http=True,
            json_response=True,
            transport_security=transport_security(),
        )
        try:
            async with server.session_manager.run():
                yield
        finally:
            self._app = None


mcp_app = _McpApp()


def mount_mcp(api: Starlette) -> None:
    """Route /mcp and the protected-resource metadata to the MCP server."""
    api.router.routes.append(Route(MCP_PATH, endpoint=mcp_app))
    api.router.routes.append(Route(METADATA_PATH, endpoint=mcp_app))
