"""Typed errors of the SPARETECH connector. Messages never carry credentials, tokens or response bodies."""
from __future__ import annotations

from parser.core.errors import AppError


class SparetechError(AppError):
    code = "PARTNER_SPARETECH_ERROR"


class SparetechAuthError(SparetechError):
    """401/403: wrong client id/secret, expired token, or the daily token quota is used up."""
    code = "PARTNER_SPARETECH_AUTH"


class SparetechRateLimited(SparetechError):
    code = "PARTNER_SPARETECH_RATE_LIMITED"
    retryable = True


class SparetechUnavailable(SparetechError):
    code = "PARTNER_SPARETECH_UNAVAILABLE"
    retryable = True


class SparetechRequestError(SparetechError):
    """Another 4xx, or a setting we refuse before sending (environment, field mapping)."""
    code = "PARTNER_SPARETECH_REQUEST_REFUSED"


class SparetechInvalidResponse(SparetechError):
    code = "PARTNER_SPARETECH_INVALID_RESPONSE"


class SparetechLimitError(SparetechError):
    code = "PARTNER_SPARETECH_LIMIT"


class SparetechWriteRefused(SparetechError):
    """A request that is not a documented read (or the token request) was about to be sent. Never sent."""
    code = "PARTNER_SPARETECH_WRITE_REFUSED"


__all__ = ["SparetechAuthError", "SparetechError", "SparetechInvalidResponse", "SparetechLimitError",
           "SparetechRateLimited", "SparetechRequestError", "SparetechUnavailable", "SparetechWriteRefused"]
