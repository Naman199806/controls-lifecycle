"""The diagnostic bundle a plant sends us: connection settings, tag health, recent events and versions, with every
secret taken out first. `scan_for_secrets` runs over the finished bundle and the build fails closed if anything is left."""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from .errors import PlantkitError

REDACTED = "[removed]"
_SECRET_KEY = re.compile(r"(pass(word|wd)?|pwd|secret|token|api[_-]?key|private[_-]?key|credential|authorization|"
                         r"cookie|bearer|passphrase|client[_-]?secret|key[_-]?pem)", re.I)
_VALUE_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]+-----.*?(-----END [A-Z ]+-----|$)", re.S),                 # PEM keys and certificates
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\s*[=:]\s*\S+"),
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),                                              # user:pass@ in a URL
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b"),             # JWT
    re.compile(r"\b[A-Za-z0-9+/]{60,}={0,2}\b"),                                                 # long base64 blobs (DER certs, keys)
]
_HOST = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b|(?<=://)[A-Za-z0-9.-]+(?=[:/])")


def redact_text(s: str, hide_hosts: bool = False) -> str:
    for rx in _VALUE_PATTERNS:
        s = rx.sub(REDACTED, s)
    return _HOST.sub("[host]", s) if hide_hosts else s


def redact(obj: Any, hide_hosts: bool = False) -> Any:
    """Copy of `obj` with secret-named fields blanked and secret-looking text replaced."""
    if isinstance(obj, dict):
        return {k: (REDACTED if _SECRET_KEY.search(str(k)) and v not in (None, "", False) else redact(v, hide_hosts))
                for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v, hide_hosts) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj, hide_hosts)
    return obj


def scan_for_secrets(text: str) -> list[str]:
    """What still looks like a secret in `text` (empty = clean). Used as a last check and in the tests."""
    found = []
    for rx in _VALUE_PATTERNS:
        for m in rx.finditer(text):
            if m.group(0) != REDACTED:
                found.append(m.group(0)[:20] + "...")
    return found


def build_bundle(*, connection: dict, signals: Iterable[dict], events: Iterable[dict], versions: dict[str, str],
                 log_lines: Iterable[str] = (), hide_hosts: bool = False, now: Optional[datetime] = None) -> bytes:
    """A zip: summary.json, signals.csv-style rows in the json, events, the last log lines, README.txt. No secrets."""
    now = now or datetime.now(timezone.utc)
    body = redact({"generated_at": now.isoformat(), "connection": connection, "signals": list(signals)[:2000],
                   "events": list(events)[:500], "versions": versions}, hide_hosts)
    logs = "\n".join(redact_text(str(line)[:500], hide_hosts) for line in list(log_lines)[-300:])
    summary = json.dumps(body, indent=2, sort_keys=True, default=str)
    left = scan_for_secrets(summary) + scan_for_secrets(logs)
    if left:
        raise PlantkitError("The bundle still contains something that looks like a secret, so it was not created.",
                            details={"count": len(left)})
    readme = ("Diagnostic bundle from the plant connection page.\n\nIt holds connection settings (passwords, keys and tokens\n"
              "removed), the last value and age of each tag, recent connection events and software versions.\n"
              "It holds no machine data beyond the last value of each mapped tag, and nothing was written to your plant.\n"
              "Open summary.json to see exactly what is in it before you send it.\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", readme)
        z.writestr("summary.json", summary)
        z.writestr("log-tail.txt", logs)
    return buf.getvalue()


__all__ = ["REDACTED", "build_bundle", "redact", "redact_text", "scan_for_secrets"]
