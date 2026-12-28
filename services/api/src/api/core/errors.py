"""Central exception -> HTTP mapping. The ONE place codes become statuses."""
from __future__ import annotations

import csv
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
    "CONTRIBUTION_OFF": 403,
    "CONTRIBUTION_SORT_NOT_ALLOWED": 400,
    "STORE_NOT_FOUND": 404,
    "STORE_FORBIDDEN": 403,
    "STORE_LAST_OWNER": 409,
    "GOALS_FORBIDDEN": 403,
    "STORAGE_DOCUMENT_TOO_LARGE": 413,
    "STORAGE_NOT_CONFIGURED": 503,
    "STORAGE_REQUEST_FAILED": 502,
    "STORE_INVALID_CURSOR": 400,
    "STORE_INVALID_INPUT": 422,
    "STORE_INVALID_TRANSITION": 409,
    "STORE_DRAFT_CHANGED": 409,
    "NOT_FOUND": 404,
    "PAYLOAD_TOO_LARGE": 413,
    "IMAGE_REFUSED": 422,
    "IMAGE_FORMAT_NOT_SUPPORTED": 415,
    "IMAGE_UNREADABLE": 422,
    "IMAGE_TOO_LARGE": 413,
    "PARSER_L5X_INVALID": 422,
    "PARSER_FORMAT_UNSUPPORTED": 415,
    "AI_PROVIDER_NOT_CONFIGURED": 503,
    "AI_PROVIDER_UNAVAILABLE": 503,
    "AI_OFF": 403,
    "RULES_SOURCE_MISSING": 500,
    "NOT_READY": 503,
    "CAD_TEMPLATE_UNKNOWN": 422,
    "CAD_PARAMS_INVALID": 422,
    "CAD_BUILD_UNAVAILABLE": 500,
    "CAD_BUILD_FAILED": 500,
    "CAD_MODEL_UNSUPPORTED": 415,
    "CAD_MODEL_TOO_LARGE": 413,
    "CAD_MODEL_TOO_COMPLEX": 422,
    "CAD_MODEL_TIMEOUT": 422,
    "CAD_MODEL_UNREADABLE": 422,
    "RULES_RETROFIT_INVALID": 422,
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


HTTP_STATUS_CODES = {
    400: "REQUEST_MALFORMED", 401: "AUTH_INVALID", 403: "FORBIDDEN", 404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED", 413: "PAYLOAD_TOO_LARGE", 415: "UNSUPPORTED_MEDIA_TYPE",
    422: "REQUEST_INVALID", 429: "RATE_LIMITED", 501: "NOT_IMPLEMENTED", 503: "SERVICE_UNAVAILABLE",
}


def error_body(code: str, message: str) -> dict:
    """Single error shape for every response.

    `detail` keeps v1 clients working; `error` is the standard (code, message, request_id).
    """
    rid = get_request_id()
    return {"detail": message, "error": {"code": code, "message": message, "request_id": rid}}


def _json(status: int, content: dict, headers: dict | None = None, code: str | None = None) -> JSONResponse:
    h = dict(headers or {})
    if code:
        h["x-error-code"] = code  # read by the access log; harmless to clients
    return JSONResponse(status_code=status, content=content, headers=h)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        code = getattr(exc, "code", None) or HTTP_STATUS_CODES.get(exc.status_code, f"HTTP_{exc.status_code}")
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return _json(exc.status_code, error_body(code, message),
                     headers=getattr(exc, "headers", None), code=code)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        fields = [".".join(str(p) for p in e["loc"]) for e in exc.errors()]
        fields = [f.removeprefix("body.") for f in fields]
        msg = "Invalid request: " + ", ".join(dict.fromkeys(fields)) if fields else "Invalid request"
        return _json(422, error_body("REQUEST_INVALID", msg), code="REQUEST_INVALID")



def _report(exc: Exception, route: str, code: str | None) -> None:
    """Brief 279: a 5xx or unhandled error goes to the scrubbed, grouped error log (never raises)."""
    try:
        from .error_reports import capture_exception
        capture_exception(exc, route=route, code=code)
    except Exception:  # reporting must never turn a clean 500 into a crash
        log.warning("error_report_failed")


def _refused_by_the_data(exc: Exception) -> tuple[int, str, str] | None:
    """Brief 370: a file that is no table, or a change the database refuses, is the caller's error, not a crash."""
    if isinstance(exc, csv.Error):
        return 422, "REQUEST_INVALID", "The file could not be read as a table"
    state = getattr(getattr(exc, "orig", None), "sqlstate", None)
    if state == "23503":                                    # a reference to something that is not there
        if "still referenced" in str(exc.orig):
            return 409, "CONFLICT", "It is still used elsewhere"
        return 404, "STORE_NOT_FOUND", "Not found"
    if state == "23505":
        return 409, "CONFLICT", "It already exists"
    return None


def exception_response(exc: Exception, route: str = "unmatched") -> JSONResponse:
    refused = _refused_by_the_data(exc)
    if refused is not None:
        status, code, message = refused
        log.info("refused by the data", extra={"code": code})
        return _json(status, error_body(code, message), code=code)
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        status = status_for(code)
        if status >= 500:
            log.error("app_error", extra={"code": code}, exc_info=exc)
            _report(exc, route, code)
        message = str(getattr(exc, "message", "") or "Request failed")
        return _json(status, error_body(code, message), code=code)
    log.error("unhandled_exception", extra={"code": "INTERNAL"}, exc_info=exc)
    _report(exc, route, "INTERNAL")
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
            route = getattr(scope.get("route"), "path", None) or "unmatched"
            await exception_response(exc, route)(scope, receive, send)


__all__ = ["CODE_TO_STATUS", "HTTPException", "install_error_handlers", "status_for"]
