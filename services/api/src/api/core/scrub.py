"""Scrub personal data and secrets out of text before it is stored as an error report (brief 279).

Used for API and web error reports. Everything that reaches the error log goes through ``scrub_text`` or
``scrub_value`` first. Request ids are kept (they are how a bug is traced); tokens, passwords, connection strings,
e-mail addresses, phone numbers, IP addresses and user folder names are not.
"""
from __future__ import annotations

import re
from typing import Any

REDACTED = "[redacted]"
MAX_TEXT = 500
MAX_DEPTH = 4
MAX_ITEMS = 30

# Keys whose value is never kept, whatever it looks like.
SENSITIVE_KEY = re.compile(
    r"key|token|secret|passw|authorization|cookie|session|dsn|credential|bearer|jwt|email|e-mail|phone|mobile|"
    r"address|name|ssn|birth|signature|cert", re.I)

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # connection strings and URLs with credentials: scheme://user:pass@host
    (re.compile(r"\b([a-z][a-z0-9+.-]{1,20})://[^\s/@:]+(?::[^\s/@]*)?@", re.I), r"\1://" + REDACTED + "@"),
    # Authorization headers and bearer tokens
    (re.compile(r"\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}", re.I), r"\1 " + REDACTED),
    # JSON web tokens
    (re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"), REDACTED),
    # key=value or key: value for secret-looking keys (query strings, form bodies, log fragments)
    (re.compile(r"(?i)\b([a-z0-9_.-]*(?:key|token|secret|passw(?:or)?d|pwd|authorization|cookie|session|dsn|"
                r"credential|signature)[a-z0-9_.-]*)(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&\"'}]+)"),
     r"\1\2" + REDACTED),
    # e-mail addresses
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"), REDACTED),
    # well-known token prefixes
    (re.compile(r"\b(?:sk|pk|rk|ghp|gho|xox[abp]|AKIA|AIza)[-_A-Za-z0-9]{12,}"), REDACTED),
    # IPv4 addresses
    (re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"), "[ip]"),
    # phone numbers: +1 555 123 4567, (555) 123-4567, 555-123-4567
    (re.compile(r"(?<![\w.])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\w)"), "[phone]"),
    # a data file's name: customer file names (line, plant or person names) are not ours to keep
    (re.compile(r"(?i)[\w .()-]+\.(?:csv|xlsx?|xlsm|l5x|l5k|acd|aml|zip|pdf|json|xml|txt|dwg|dxf)\b"), "[file]"),
    # a user's folder name in a path
    (re.compile(r"(?i)([A-Za-z]:[\\/]+Users[\\/]+)[^\\/\s]+"), r"\1[user]"),
    (re.compile(r"(/(?:home|Users)/)[^/\s]+"), r"\1[user]"),
)
_OPAQUE = re.compile(r"\b[A-Za-z0-9_+=-]{32,}\b")  # hex, base64, api keys: 32+ chars with no spaces
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def _opaque(m: "re.Match[str]") -> str:
    return m.group(0) if _UUID.match(m.group(0)) else REDACTED  # request ids are UUIDs and stay
_URL_QUERY = re.compile(r"(https?://[^\s?#]+)\?[^\s#]*")


def scrub_text(text: Any, limit: int = MAX_TEXT) -> str:
    """Redact secrets and personal data in free text and cut it to ``limit`` characters."""
    s = "" if text is None else str(text)
    s = _URL_QUERY.sub(r"\1", s)  # query strings carry tokens and ids: keep the path only
    for pattern, repl in _PATTERNS:
        s = pattern.sub(repl, s)
    s = _OPAQUE.sub(_opaque, s)
    s = s.replace("\r", " ").replace("\x00", "")
    return s if len(s) <= limit else s[:limit] + "…"


def scrub_value(value: Any, *, _depth: int = 0) -> Any:
    """Scrub a JSON-like value: secret-looking keys lose their value, strings are scrubbed, size is bounded."""
    if _depth >= MAX_DEPTH:
        return REDACTED
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for i, (k, v) in enumerate(value.items()):
            if i >= MAX_ITEMS:
                break
            key = scrub_text(k, 80)
            out[key] = REDACTED if SENSITIVE_KEY.search(str(k)) else scrub_value(v, _depth=_depth + 1)
        return out
    if isinstance(value, (list, tuple, set)):
        return [scrub_value(v, _depth=_depth + 1) for v in list(value)[:MAX_ITEMS]]
    if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
        return value
    return scrub_text(value)


def scrub_path(path: Any) -> str:
    """A page path or URL for a report: no query string, no fragment, ids kept out of the grouping elsewhere."""
    s = str(path or "")
    s = s.split("#", 1)[0].split("?", 1)[0]
    return scrub_text(s, 200)


__all__ = ["REDACTED", "SENSITIVE_KEY", "scrub_path", "scrub_text", "scrub_value"]
