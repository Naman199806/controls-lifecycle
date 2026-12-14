"""What an audit row says about the caller's device and the change (brief 206). Pure and small.

``client_detail`` gives the IP address and a device type (phone, tablet, desktop, script): never the raw user agent.
Routes add a before/after summary with ``note_change``; the audit middleware merges it into the row's detail. Summaries
hold names and counts, never free text from a body, secrets or tokens, and are capped.
"""
from __future__ import annotations

from typing import Any, Mapping

from store.permissions import device_type

MAX_KEYS = 20
MAX_TEXT = 200
_SECRETISH = ("token", "secret", "password", "key", "hash", "authorization")


def _header(scope: Mapping[str, Any], name: bytes) -> str | None:
    for k, v in scope.get("headers") or []:
        if k.lower() == name:
            return v.decode("latin-1")
    return None


def client_detail(scope: Mapping[str, Any]) -> dict[str, str]:
    """{"ip", "device"} for a request scope. The first X-Forwarded-For hop is used when a proxy sets it (the deployment
    puts one trusted proxy in front); otherwise the socket address."""
    fwd = _header(scope, b"x-forwarded-for")
    ip = (fwd.split(",")[0].strip() if fwd else None) or (scope.get("client") or (None,))[0]
    out = {"device": device_type(_header(scope, b"user-agent"))}
    if ip:
        out["ip"] = str(ip)[:64]
    return out


def clean_summary(summary: Mapping[str, Any] | None) -> dict[str, Any]:
    """Keep a before/after summary small and safe: capped keys and text, secret-looking keys dropped."""
    out: dict[str, Any] = {}
    for k, v in list((summary or {}).items())[:MAX_KEYS]:
        key = str(k)[:40]
        if any(s in key.lower() for s in _SECRETISH):
            continue
        if isinstance(v, Mapping):
            out[key] = clean_summary(v)
        elif isinstance(v, (list, tuple)):
            out[key] = [str(i)[:MAX_TEXT] for i in v[:MAX_KEYS]]
        elif isinstance(v, (int, float, bool)) or v is None:
            out[key] = v
        else:
            out[key] = str(v)[:MAX_TEXT]
    return out


def note_change(request: Any, *, before: Mapping[str, Any] | None = None, after: Mapping[str, Any] | None = None,
                **extra: Any) -> None:
    """Attach a before/after summary to this request's audit row (merged by the audit middleware)."""
    d = request.state._state.setdefault("audit_detail", {})
    if before is not None:
        d["before"] = clean_summary(before)
    if after is not None:
        d["after"] = clean_summary(after)
    d.update(clean_summary(extra))


__all__ = ["clean_summary", "client_detail", "note_change"]
