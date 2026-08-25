"""Domain exceptions and their HTTP mapping.

Two rules, both deliberate:

  * Internal code catches, logs and returns a well-formed fallback where it sensibly can.
    Only genuinely unserviceable requests raise.
  * At the edge, exceptions become status codes with GENERIC messages. A stack trace, a
    SQL fragment or a connection string in a response body is an information leak, so the
    detail is logged server-side and the client gets a stable, non-leaky shape.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import Request, status
from fastapi.responses import JSONResponse

_log = logging.getLogger("api.errors")


class ApiError(Exception):
    """Base for anything the API raises deliberately."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "internal_error"
    public_message: str = "The request could not be completed."

    def __init__(self, message: str | None = None, *, details: Any = None,
                 headers: dict[str, str] | None = None) -> None:
        super().__init__(message or self.public_message)
        self.details = details
        # For statuses whose contract includes a header - 429 must carry Retry-After, or a
        # client has no way to back off correctly.
        self.headers = headers or {}
        self._message = message

    def to_body(self, request_id: str) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                # deliberate: the caller's own message is shown only for 4xx, where it
                # describes what THEY did wrong and cannot leak internals
                "message": (self._message or self.public_message)
                if self.status_code < 500 else self.public_message,
                "details": self.details if self.status_code < 500 else None,
                "request_id": request_id,
            }
        }


class NotFoundError(ApiError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"
    public_message = "The requested resource does not exist."


class ValidationError(ApiError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "validation_error"
    public_message = "The request was not valid."


class ConflictError(ApiError):
    status_code = status.HTTP_409_CONFLICT
    code = "conflict"
    public_message = "The request conflicts with the current state."


class DependencyUnavailableError(ApiError):
    """A collaborator the request needs is down - the database or the model provider."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "dependency_unavailable"
    public_message = "A required backend service is unavailable. Try again shortly."


class SetupRequiredError(ApiError):
    """The working tables have not been created yet."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "setup_required"
    public_message = ("The working tables are missing. Run 'python main.py setup' on the "
                      "server, then retry.")


def _request_id(request: Request) -> str:
    existing = request.headers.get("x-request-id")
    return existing or uuid.uuid4().hex[:12]


async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    request_id = _request_id(request)
    log = _log.warning if exc.status_code < 500 else _log.error
    log("%s %s -> %s %s: %s", request.method, request.url.path, exc.status_code,
        exc.code, exc, exc_info=exc.status_code >= 500)
    return JSONResponse(status_code=exc.status_code, content=exc.to_body(request_id),
                        headers={"x-request-id": request_id, **exc.headers})


async def llm_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """The model provider failed. That is a 503, not a 500.

    The distinction is not pedantry - it decides where the person debugging it looks. An
    expired or unpaid API key raised straight through as an "unexpected error" sends them
    into the application code; a 503 naming the provider sends them to the provider account,
    which is where the problem actually is. The provider's own message is NOT forwarded: it
    can contain account identifiers, and the client can do nothing with it either way.
    """
    request_id = _request_id(request)
    _log.error("%s %s -> model provider unavailable: %s [request_id=%s]",
               request.method, request.url.path, exc, request_id)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"error": {
            "code": "model_provider_unavailable",
            "message": ("The AI provider did not answer. It may be unreachable, rate "
                        "limited, or the configured API key may be rejected - check the "
                        "server log and 'python main.py doctor'. Nothing was recorded."),
            "details": None,
            "request_id": request_id,
        }},
        headers={"x-request-id": request_id, "Retry-After": "30"},
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Last resort. Nothing about `exc` reaches the client except the correlation id."""
    request_id = _request_id(request)
    _log.exception("%s %s -> unhandled %s [request_id=%s]",
                   request.method, request.url.path, type(exc).__name__, request_id)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"error": {"code": "internal_error",
                           "message": "An unexpected error occurred.",
                           "details": None, "request_id": request_id}},
        headers={"x-request-id": request_id},
    )
