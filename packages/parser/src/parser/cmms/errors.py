"""Typed errors of the CMMS connectors. Messages never carry keys, headers or response bodies."""
from __future__ import annotations

from parser.core.errors import AppError


class CmmsError(AppError):
    """Base of every CMMS connector error."""
    code = "PARSER_CMMS_ERROR"


class CmmsAuthError(CmmsError):
    """401/403: the key is wrong, expired or lacks read access. A person must fix it; no retry."""
    code = "PARSER_CMMS_AUTH"


class CmmsRateLimited(CmmsError):
    """429 after every bounded retry. Retryable later (the next sync, or the job's own retry)."""
    code = "PARSER_CMMS_RATE_LIMITED"
    retryable = True


class CmmsUnavailable(CmmsError):
    """5xx, timeout or connection failure after every bounded retry."""
    code = "PARSER_CMMS_UNAVAILABLE"
    retryable = True


class CmmsRequestError(CmmsError):
    """Another 4xx: the request was refused (wrong base URL, unknown resource)."""
    code = "PARSER_CMMS_REQUEST_REFUSED"


class CmmsInvalidResponse(CmmsError):
    """The answer is not the JSON shape we read (not JSON, missing list, wrong types)."""
    code = "PARSER_CMMS_INVALID_RESPONSE"


class CmmsLimitError(CmmsError):
    """More pages or records than one sync reads. Nothing is written; details say which limit."""
    code = "PARSER_CMMS_LIMIT"


class CmmsWriteRefused(CmmsError):
    """A request that could change the CMMS was about to be sent. Never sent: we are read-only."""
    code = "PARSER_CMMS_WRITE_REFUSED"


__all__ = [
    "CmmsAuthError", "CmmsError", "CmmsInvalidResponse", "CmmsLimitError", "CmmsRateLimited",
    "CmmsRequestError", "CmmsUnavailable", "CmmsWriteRefused",
]
