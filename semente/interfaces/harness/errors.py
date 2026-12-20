"""Error envelope and exception handlers for the base HTTP API.

The envelope is scoped to ``/v1``; other routes keep FastAPI's default shape.
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from semente.logging import log_error


class APIError(Exception):
    """A deliberate base-API error returned through the ``/v1`` envelope."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "validation_error",
    429: "too_many_requests",
}


def _payload(code: str, message: str, details: Any = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def _is_api(request: Request, prefix: str) -> bool:
    path = request.url.path
    return path == prefix or path.startswith(prefix + "/")


def install_error_handlers(app, prefix: str) -> None:
    """Install the ``/v1`` error handlers once per app."""
    if getattr(app.state, "_semente_api_error_handlers", False):
        return
    app.state._semente_api_error_handlers = True

    @app.exception_handler(APIError)
    async def _api_error(request: Request, exc: APIError):
        return JSONResponse(
            _payload(exc.code, exc.message, exc.details),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        if not _is_api(request, prefix):
            return JSONResponse(
                {"detail": exc.detail},
                status_code=exc.status_code,
                headers=exc.headers,
            )
        code = _HTTP_CODES.get(exc.status_code, f"http_{exc.status_code}")
        if isinstance(exc.detail, str):
            message, details = exc.detail, None
        else:
            message, details = "Request failed.", exc.detail
        return JSONResponse(
            _payload(code, message, details),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        errors = jsonable_encoder(exc.errors())
        if not _is_api(request, prefix):
            return JSONResponse({"detail": errors}, status_code=422)
        return JSONResponse(
            _payload("validation_error", "Request validation failed.", errors),
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def _unexpected_error(request: Request, exc: Exception):
        if not _is_api(request, prefix):
            return PlainTextResponse("Internal Server Error", status_code=500)
        log_error("base API: unhandled error", exc_info=True)
        return JSONResponse(
            _payload("internal_error", "Internal server error."),
            status_code=500,
        )
