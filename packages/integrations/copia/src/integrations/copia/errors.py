"""Typed errors of the Copia connector. Messages never carry the token, headers or response bodies."""
from __future__ import annotations

from parser.core.errors import AppError


class CopiaError(AppError):
    """Base of every Copia connector error."""
    code = "PARTNER_COPIA_ERROR"


class CopiaAuthError(CopiaError):
    """401/403: the token is wrong, expired, or lacks a read scope (repository/site/project/job read)."""
    code = "PARTNER_COPIA_AUTH"


class CopiaRateLimited(CopiaError):
    """429 after every bounded retry (Copia: 400 requests/min per user, Retry-After honoured)."""
    code = "PARTNER_COPIA_RATE_LIMITED"
    retryable = True


class CopiaUnavailable(CopiaError):
    """5xx, timeout or connection failure after every bounded retry."""
    code = "PARTNER_COPIA_UNAVAILABLE"
    retryable = True


class CopiaRequestError(CopiaError):
    """Another 4xx, or a setting we refuse before sending (address, organization name)."""
    code = "PARTNER_COPIA_REQUEST_REFUSED"


class CopiaInvalidResponse(CopiaError):
    """The answer is not the documented shape (not JSON, no `data` list, a broken ZIP)."""
    code = "PARTNER_COPIA_INVALID_RESPONSE"


class CopiaLimitError(CopiaError):
    """More pages, objects or bytes than one sync reads. Nothing is stored; details say which limit."""
    code = "PARTNER_COPIA_LIMIT"


class CopiaWriteRefused(CopiaError):
    """A request that is not one of the documented reads was about to be sent. Never sent."""
    code = "PARTNER_COPIA_WRITE_REFUSED"


__all__ = [
    "CopiaAuthError", "CopiaError", "CopiaInvalidResponse", "CopiaLimitError", "CopiaRateLimited",
    "CopiaRequestError", "CopiaUnavailable", "CopiaWriteRefused",
]
