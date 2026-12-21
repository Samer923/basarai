"""What a tool needs to act for the signed-in User."""

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.types import CallToolResult, TextContent
from supabase import Client

from app.core.auth import resolve_profile
from app.core.supabase import get_service_client
from app.services.errors import ServiceError


def current_user_id() -> str:
    """The internal id of the User the access token was issued for, creating their profile on first use."""
    access = get_access_token()
    if access is None or not access.subject:
        raise RuntimeError("MCP tool called without an authenticated Agent")
    return resolve_profile(access.subject)


def service_client() -> Client:
    """The Supabase client the services take."""
    return get_service_client()


def service_error_result(error: ServiceError) -> CallToolResult:
    """Report a refused operation to the Agent with the web API's error code."""
    return CallToolResult(
        content=[TextContent(type="text", text=f"{error.code}: {error.message}")],
        structured_content={"error": {"code": error.code, "message": error.message}},
        is_error=True,
    )
