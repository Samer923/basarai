from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse

from app.services.errors import (
    ConflictError,
    InternalError,
    LimitReachedError,
    NotFoundError,
    ServiceError,
    UpstreamError,
    ValidationError,
)

_STATUS_BY_ERROR = {
    NotFoundError: 404,
    ConflictError: 409,
    LimitReachedError: 429,
    ValidationError: 400,
    UpstreamError: 502,
    InternalError: 500,
}


async def service_error_handler(_request: Request, error: ServiceError) -> JSONResponse:
    """Turn a service-layer error into the web API's error response."""
    status_code = next(
        (status for kind, status in _STATUS_BY_ERROR.items() if isinstance(error, kind)), 500
    )
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": error.code, "message": error.message, "request_id": str(uuid4())}},
    )
