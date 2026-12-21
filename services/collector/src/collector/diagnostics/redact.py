"""Remove secrets, addresses and personal data from anything that leaves the plant PC. Errs on the side of removing."""
from __future__ import annotations

import re
from typing import Any, Iterable

REDACTED = "[redacted]"
_SECRET_KEY = re.compile(r"(pass(word|wd)?|secret|token|api[_-]?key|authorization|credential|cookie|private)", re.I)
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z ]+-----.*?(-----END [A-Z ]+-----|$)", re.S), REDACTED),
    (re.compile(r"([a-z][a-z0-9+.-]*://)[^/\s\"'@]+@", re.I), r"\1[redacted]@"),              # credentials in a URL
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [redacted]"),
    (re.compile(r"(?i)((?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|x-api-key|authorization)[\"']?\s*[=:]\s*)"
                r"(?!\[|bearer |basic )[\"']?[^\s\"',;}\]]+[\"']?"), r"\1[redacted]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), REDACTED),
    (re.compile(r"\b(sk|pk|clc|cl|key)_[A-Za-z0-9_-]{12,}"), REDACTED),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
    (re.compile(r"(?i)([A-Z]:\\+Users\\+|/home/)[^\\/\s\"']+"), r"\1[user]"),
    (re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\w|\.\d)"), "[ip]"),
    # IPv6: eight-ish groups, or a "::" form (a clock time has three groups and no "::")
    (re.compile(r"(?<![\w:])(?:[0-9a-f]{1,4}:){4,7}[0-9a-f]{1,4}(?![\w:])", re.I), "[ip]"),
    (re.compile(r"(?<![\w:])(?:[0-9a-f]{1,4}:){1,6}:(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4}){0,5})?(?![\w:])", re.I), "[ip]"),
    (re.compile(r"(?<![\w:])::(?:[0-9a-f]{1,4}:){0,5}[0-9a-f]{1,4}(?![\w:])", re.I), "[ip]"),
]


def redact_text(text: str, secrets: Iterable[str] = ()) -> str:
    for s in secrets:                                        # the values we know are secret, wherever they appear
        if s and len(s) >= 4:
            text = text.replace(s, REDACTED)
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


def redact(value: Any, secrets: Iterable[str] = ()) -> Any:
    secrets = list(secrets)
    if isinstance(value, dict):
        return {redact_text(str(k), secrets): REDACTED if _SECRET_KEY.search(str(k)) and isinstance(v, str)
                else redact(v, secrets) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, secrets) for v in value]
    if isinstance(value, str):
        return redact_text(value, secrets)
    return value
