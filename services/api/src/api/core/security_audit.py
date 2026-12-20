"""Audit-log export for plant IT (brief 295): pure selection and formatting. No database, no web framework.

The audit trail (brief 101, append-only) holds every mutating request. This module picks the rows an IT reviewer asks
for (admin and permission changes, sign-ins, data exports), labels them and writes them as CSV or JSON. Only named
fields leave: id, time, category, action, user, method, route, status, source, ip, request id. Never ``detail`` whole,
never a request body, never a token. CSV cells that start with = + - @ are prefixed with a quote (formula injection).
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any, Iterable, Sequence

from .security import classify_action

CATEGORIES = ("admin_change", "permission_change", "sign_in", "data_export")
MIN_RETENTION_DAYS = 365
CSV_COLUMNS = ["id", "at", "category", "action", "user_id", "method", "route", "status_code", "source", "ip",
               "request_id"]


def select_entries(entries: Iterable[Any], categories: Iterable[str] | None = None) -> list[tuple[Any, str]]:
    """(entry, category) for each security-relevant row, newest first. Database-trigger rows are row-level and skipped."""
    wanted = set(categories) if categories else set(CATEGORIES)
    out = []
    for e in entries:
        if getattr(e, "source", "api") == "db":
            continue
        cat = classify_action(e.method, e.route, e.action)
        if cat in wanted:
            out.append((e, cat))
    return sorted(out, key=lambda p: p[0].id, reverse=True)


def _row(e: Any, cat: str) -> dict[str, Any]:
    detail = e.detail if isinstance(e.detail, dict) else {}
    return {"id": e.id, "at": e.at.isoformat(), "category": cat, "action": e.action,
            "user_id": None if e.user_id is None else str(e.user_id), "method": e.method, "route": e.route,
            "status_code": e.status_code, "source": e.source, "ip": detail.get("ip"), "request_id": e.request_id}


def _safe(v: Any) -> Any:
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v


def entries_to_csv(selected: Sequence[tuple[Any, str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    for e, cat in selected:
        r = _row(e, cat)
        w.writerow([_safe("" if r[c] is None else r[c]) for c in CSV_COLUMNS])
    return buf.getvalue()


def entries_to_json(selected: Sequence[tuple[Any, str]], *, tenant_id: str, retention_days: int,
                    generated_at: datetime, sample: bool = False) -> str:
    return json.dumps({
        "tenant_id": tenant_id, "generated_at": generated_at.isoformat(), "retention_days": retention_days,
        "sample": sample, "count": len(selected), "categories": list(CATEGORIES),
        "entries": [_row(e, c) for e, c in selected],
    }, indent=1)


__all__ = ["CATEGORIES", "CSV_COLUMNS", "MIN_RETENTION_DAYS", "entries_to_csv", "entries_to_json", "select_entries"]
