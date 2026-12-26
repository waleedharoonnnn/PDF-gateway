"""One JSON error shape for every error: ``{"error": {"code": ..., "message": ...}}``.

Messages are fixed text. Stack traces, exception messages and request values are never
sent to the client, and logs get the exception type and frames only, because messages
can quote file names or document text.
"""

from __future__ import annotations

import logging
import traceback

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("app")

_STATUS_CODES = {
    400: "bad_request",
    401: "not_signed_in",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    410: "gone",
    413: "too_large",
    415: "unsupported_media_type",
    422: "invalid_request",
    429: "too_many_requests",
    503: "unavailable",
}

_STATUS_MESSAGES = {
    400: "The request could not be read.",
    401: "Sign in or continue as a guest first.",
    403: "This is not allowed.",
    404: "Not found.",
    405: "This method is not allowed here.",
    413: "The upload is too large.",
    422: "The request is not valid.",
    429: "Too many requests. Wait a few minutes and try again.",
    503: "The service is busy. Try again shortly.",
}


class ApiError(HTTPException):
    """An error with a fixed code and message for the client."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(status_code=status, detail=message)
        self.code = code
        self.message = message


def error_body(code: str, message: str) -> dict[str, dict[str, str]]:
    return {"error": {"code": code, "message": message}}


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(error_body(code, message), status_code=status)


def log_exception(where: str, exc: BaseException) -> None:
    """Log the exception type and frames, never its message."""
    frames = "".join(traceback.format_tb(exc.__traceback__))
    log.error("%s: %s\n%s", where, type(exc).__name__, frames)


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    if isinstance(exc, ApiError):
        return error_response(exc.status_code, exc.code, exc.message)
    status = exc.status_code
    code = _STATUS_CODES.get(status, "error")
    message = _STATUS_MESSAGES.get(status, "The request failed.")
    return JSONResponse(error_body(code, message), status_code=status, headers=exc.headers)


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Name the field, never echo the value (it could be a file name).
    where = ""
    errors = exc.errors()
    if errors:
        loc = [str(p) for p in errors[0].get("loc", ())]
        if loc:
            where = " Check " + ".".join(loc) + "."
    return error_response(422, "invalid_request", "The request is not valid." + where)


async def _database_down(request: Request, exc: Exception) -> JSONResponse:
    log_exception("database error", exc)
    return error_response(
        503, "database_unavailable", "The database is not reachable. Try again shortly."
    )


async def _storage_error(request: Request, exc: Exception) -> JSONResponse:
    log_exception("file storage error", exc)
    return error_response(503, "storage_unavailable", "Stored files are not reachable right now.")


async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
    log_exception("unhandled error", exc)
    return error_response(500, "internal_error", "Something went wrong on our side.")


def install(app: FastAPI) -> None:
    from sqlalchemy.exc import InterfaceError, OperationalError

    from app.filestore import StorageError

    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(OperationalError, _database_down)
    app.add_exception_handler(InterfaceError, _database_down)
    app.add_exception_handler(StorageError, _storage_error)
    app.add_exception_handler(Exception, _unexpected)
