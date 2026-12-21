from uuid import uuid4

from fastapi import HTTPException

from app.services.errors import (
    ConflictError,
    NotFoundError,
    ServiceError,
    ValidationError,
)

_STATUS_BY_ERROR = {NotFoundError: 404, ConflictError: 409, ValidationError: 400}


def to_http_error(error: ServiceError) -> HTTPException:
    """Turn a service-layer error into the web API's error response."""
    status_code = next(
        (status for kind, status in _STATUS_BY_ERROR.items() if isinstance(error, kind)), 500
    )
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": error.code, "message": error.message, "request_id": str(uuid4())}},
    )
