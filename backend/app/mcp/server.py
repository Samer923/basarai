"""Builds the MCP server and mounts it on the FastAPI app."""

import importlib
import pkgutil
from contextlib import asynccontextmanager

from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

import app.mcp.tools as tools_package
from app.config import settings
from app.mcp.auth import ClerkOAuthVerifier

MCP_PATH = "/mcp"
METADATA_PATH = "/.well-known/oauth-protected-resource/{rest:path}"

_INSTRUCTIONS = (
    "Basar creates on-brand images for the signed-in User's Brands. "
    "Start with list_brands to find the Brand to work with."
)


def build_mcp_server() -> MCPServer:
    server = MCPServer(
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
            # The public Host differs per environment; the platform terminates HTTPS.
            host="0.0.0.0",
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
