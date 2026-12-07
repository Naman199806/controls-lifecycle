"""Central exception -> HTTP mapping. The ONE place codes become statuses."""
from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .request_id import get_request_id

log = logging.getLogger("api.errors")

CODE_TO_STATUS: dict[str, int] = {
    "REQUEST_INVALID": 422,
    "RATE_LIMITED": 429,
    "UNAUTHORIZED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "PAYLOAD_TOO_LARGE": 413,
    "PARSER_L5X_INVALID": 422,
    "PARSER_FORMAT_UNSUPPORTED": 415,
    "AI_PROVIDER_NOT_CONFIGURED": 503,
    "AI_PROVIDER_UNAVAILABLE": 503,
    "RULES_SOURCE_MISSING": 500,
    "NOT_READY": 503,
    "INTERNAL": 500,
}
PREFIX_STATUS = (("PARSER_", 422), ("AI_", 502), ("RULES_", 500))


def status_for(code: str) -> int:
    if code in CODE_TO_STATUS:
        return CODE_TO_STATUS[code]
    for prefix, status in PREFIX_STATUS:
        if code.startswith(prefix):
            return status
    return 500


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message, "request_id": get_request_id()}}


def _json(status: int, content: dict, headers: dict | None = None, code: str | None = None) -> JSONResponse:
    h = dict(headers or {})
    if code:
        h["x-error-code"] = code  # read by the access log; harmless to clients
    return JSONResponse(status_code=status, content=content, headers=h)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        # v1 contract: keep {"detail"}; add request_id.
        return _json(
            exc.status_code,
            {"detail": exc.detail, "request_id": get_request_id()},
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        fields = [".".join(str(p) for p in e["loc"]) for e in exc.errors()]
        msg = "Invalid request: " + ", ".join(dict.fromkeys(fields)) if fields else "Invalid request"
        return _json(422, error_body("REQUEST_INVALID", msg), code="REQUEST_INVALID")



def exception_response(exc: Exception) -> JSONResponse:
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        status = status_for(code)
        if status >= 500:
            log.error("app_error", extra={"code": code}, exc_info=exc)
        message = str(getattr(exc, "message", "") or "Request failed")
        return _json(status, error_body(code, message), code=code)
    log.error("unhandled_exception", extra={"code": "INTERNAL"}, exc_info=exc)
    return _json(500, error_body("INTERNAL", "Internal error"), code="INTERNAL")


class ErrorMiddleware:
    """Innermost middleware: turns any escaped exception into the standard body.

    Needed because Starlette's catch-all handler runs outside user middleware, which would
    lose the X-Request-ID header and the access-log line.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = {"v": False}

        async def send_track(message):
            if message["type"] == "http.response.start":
                started["v"] = True
            await send(message)

        try:
            await self.app(scope, receive, send_track)
        except Exception as exc:
            if started["v"]:
                raise
            await exception_response(exc)(scope, receive, send)


__all__ = ["CODE_TO_STATUS", "HTTPException", "install_error_handlers", "status_for"]
