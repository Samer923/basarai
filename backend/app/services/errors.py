"""Errors raised by the service layer.

Each carries the stable error code the web API already returns, so the web routes
and the MCP tools can report the same code without knowing which rule failed.
"""


class ServiceError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class NotFoundError(ServiceError):
    """The thing does not exist, or belongs to another User."""


class ConflictError(ServiceError):
    """The change clashes with existing data, such as a duplicate Brand name."""


class ValidationError(ServiceError):
    """The input breaks a rule, such as a Brand name length or a hex color."""


class UpstreamError(ServiceError):
    """A service Basar depends on failed, such as the image provider or storage."""


class InternalError(ServiceError):
    """Something unexpected went wrong; the message holds no details."""


class LimitReachedError(ServiceError):
    """The User already has as many of something running as they may have at once."""
