"""Dependency-audit gate (brief 295): turns pip-audit / npm audit JSON into a pass or fail for CI.

    python services/api/src/api/core/security_gate.py --kind pip|npm --audit audit.json --allowlist .github/security-allowlist.json

* npm: high and critical fail, lower severities are reported only.
* pip: pip-audit gives no severity, so every known vulnerability fails (severity "unknown" fails closed).
* The allowlist waives a finding by advisory id or package name. Every entry needs a reason and an expiry within 90 days
  of today; an expired entry fails the build (exit 2) even if nothing matches it, so waivers cannot be forgotten.
Exit codes: 0 pass, 1 findings, 2 bad or expired allowlist. Deterministic; no network, no LLM.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

MAX_WAIVER_DAYS = 90
FAILING = {"high", "critical", "unknown"}


class AllowlistError(ValueError):
    pass


@dataclass(frozen=True)
class Finding:
    package: str
    severity: str
    ids: tuple[str, ...]
    title: str = ""


@dataclass
class Result:
    failing: list[Finding] = field(default_factory=list)
    waived: list[Finding] = field(default_factory=list)
    reported: list[Finding] = field(default_factory=list)


def parse_pip_audit(doc: dict[str, Any]) -> list[Finding]:
    out = []
    for dep in doc.get("dependencies", []):
        for v in dep.get("vulns") or []:
            ids = tuple(dict.fromkeys([v.get("id", ""), *v.get("aliases", [])]))
            out.append(Finding(dep.get("name", "?"), "unknown", tuple(i for i in ids if i), v.get("description", "")[:200]))
    return out


def parse_npm_audit(doc: dict[str, Any]) -> list[Finding]:
    out = []
    for name, v in (doc.get("vulnerabilities") or {}).items():
        advisories = [x for x in v.get("via", []) if isinstance(x, dict)]
        if not advisories:
            continue                       # only wraps another package; the advisory is reported on that one
        ids = []
        for a in advisories:
            url = str(a.get("url", ""))
            ids.append(url.rsplit("/", 1)[-1] if url else str(a.get("source", "")))
        out.append(Finding(name, v.get("severity", "unknown"), tuple(dict.fromkeys(i for i in ids if i)),
                           advisories[0].get("title", "")))
    return out


def load_allowlist(doc: dict[str, Any], *, today: date) -> dict[str, date]:
    """id or package -> expiry. Raises AllowlistError for an entry that is expired, undated, unexplained or too long."""
    out: dict[str, date] = {}
    for e in doc.get("entries", []):
        key = str(e.get("id", "")).strip()
        if not key:
            raise AllowlistError("allowlist entry without an id")
        if not str(e.get("reason", "")).strip():
            raise AllowlistError(f"{key}: a reason is required")
        try:
            exp = date.fromisoformat(str(e.get("expires", "")))
        except ValueError:
            raise AllowlistError(f"{key}: expires must be a date like 2027-01-31") from None
        if exp < today:
            raise AllowlistError(f"{key}: expired on {exp}; fix the finding or renew with a new reason")
        if exp > today + timedelta(days=MAX_WAIVER_DAYS):
            raise AllowlistError(f"{key}: expires more than {MAX_WAIVER_DAYS} days out")
        out[key] = exp
    return out


def evaluate(findings: list[Finding], allow: dict[str, date], *, today: date) -> Result:
    res = Result()
    for f in findings:
        if f.severity not in FAILING:
            res.reported.append(f)
        elif f.package in allow or any(i in allow for i in f.ids):
            res.waived.append(f)
        else:
            res.failing.append(f)
    return res


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--kind", choices=("pip", "npm"), required=True)
    p.add_argument("--audit", required=True)
    p.add_argument("--allowlist", required=True)
    p.add_argument("--today", default=None, help="YYYY-MM-DD (tests)")
    a = p.parse_args(argv)
    today = date.fromisoformat(a.today) if a.today else date.today()
    try:
        allow = load_allowlist(json.loads(Path(a.allowlist).read_text(encoding="utf-8")), today=today)
    except AllowlistError as e:
        print(f"ALLOWLIST: {e}")
        return 2
    raw = Path(a.audit).read_text(encoding="utf-8").strip()
    doc = json.loads(raw) if raw else {}
    findings = (parse_pip_audit if a.kind == "pip" else parse_npm_audit)(doc)
    res = evaluate(findings, allow, today=today)
    for f in res.reported:
        print(f"note  {f.package} {f.severity} {', '.join(f.ids)}")
    for f in res.waived:
        print(f"waived {f.package} {f.severity} {', '.join(f.ids)}")
    for f in res.failing:
        print(f"FAIL  {f.package} {f.severity} {', '.join(f.ids)} {f.title}")
    return 1 if res.failing else 0


if __name__ == "__main__":
    sys.exit(main())
