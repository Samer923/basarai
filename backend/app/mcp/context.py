"""What a tool needs to act for the signed-in User, and how refusals reach the Agent."""

import pydantic
from fastapi import HTTPException
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.types import CallToolResult, TextContent
from supabase import Client

from app.core.auth import resolve_profile
from app.core.supabase import get_service_client
from app.services.errors import InternalError, ServiceError, ValidationError


def current_user_id() -> str:
    """The internal id of the User the access token was issued for, creating their profile on first use.

    Raises InternalError when the profile can't be loaded.
    """
    access = get_access_token()
    if access is None or not access.subject:
        raise RuntimeError("MCP tool called without an authenticated Agent")
    try:
        return resolve_profile(access.subject)
    except HTTPException as e:
        raise InternalError(
            "INTERNAL_ERROR", "Could not load the User's profile. Please try again."
        ) from e


def service_client() -> Client:
    """The Supabase client the services take (a seam the tests patch)."""
    return get_service_client()


def validation_error(error: pydantic.ValidationError) -> ValidationError:
    """A VALIDATION_ERROR naming each bad argument, without echoing the values sent."""
    problems = [
        f"{'.'.join(str(part) for part in detail['loc']) or 'arguments'}: {detail['msg']}"
        for detail in error.errors()
    ]
    return ValidationError("VALIDATION_ERROR", "; ".join(problems))


def service_error_result(error: ServiceError, request_id: str) -> CallToolResult:
    """Report a refused operation to the Agent with the web API's error code and a request id."""
    return CallToolResult(
        content=[
            TextContent(type="text", text=f"{error.code}: {error.message} (request_id {request_id})")
        ],
        structured_content={
            "error": {"code": error.code, "message": error.message, "request_id": request_id}
        },
        is_error=True,
    )
