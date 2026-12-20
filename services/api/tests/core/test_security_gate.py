"""Brief 295: the dependency-audit gate. A high finding fails; an allowlist entry waives it only until its expiry."""
from __future__ import annotations

import json
from datetime import date

import pytest

from api.core.security_gate import (
    AllowlistError, Finding, evaluate, load_allowlist, main, parse_npm_audit, parse_pip_audit)

TODAY = date(2026, 12, 20)

PIP = {"dependencies": [
    {"name": "requests", "version": "2.0.0", "vulns": [{"id": "PYSEC-1", "aliases": ["CVE-2026-0001"], "fix_versions": ["2.1"]}]},
    {"name": "clean", "version": "1.0", "vulns": []},
    {"name": "skipped", "skip_reason": "not on PyPI"},
]}
NPM = {"vulnerabilities": {
    "lodash": {"name": "lodash", "severity": "high", "via": [
        {"source": 1100, "name": "lodash", "title": "Prototype pollution", "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc", "severity": "high"}]},
    "minor": {"name": "minor", "severity": "moderate", "via": [{"source": 5, "name": "minor", "url": "https://github.com/advisories/GHSA-low", "severity": "moderate"}]},
    "wrapper": {"name": "wrapper", "severity": "critical", "via": ["lodash"]},
}}


def allow(*entries):
    return load_allowlist({"entries": list(entries)}, today=TODAY)


def test_parse_pip_audit_lists_every_vulnerability_with_its_aliases():
    f = parse_pip_audit(PIP)
    assert [(x.package, x.ids) for x in f] == [("requests", ("PYSEC-1", "CVE-2026-0001"))]
    assert f[0].severity == "unknown"


def test_parse_npm_audit_keeps_high_and_critical_and_ignores_pure_wrappers():
    f = parse_npm_audit(NPM)
    assert {(x.package, x.severity) for x in f} == {("lodash", "high"), ("minor", "moderate")}
    assert "GHSA-aaaa-bbbb-cccc" in next(x for x in f if x.package == "lodash").ids


def test_a_high_finding_fails_and_moderate_does_not():
    res = evaluate(parse_npm_audit(NPM), allow(), today=TODAY)
    assert [x.package for x in res.failing] == ["lodash"]


def test_unknown_severity_fails_closed():
    res = evaluate(parse_pip_audit(PIP), allow(), today=TODAY)
    assert [x.package for x in res.failing] == ["requests"]


def test_allowlist_waives_by_id_until_expiry():
    a = allow({"id": "GHSA-aaaa-bbbb-cccc", "reason": "dev-only, not reachable", "expires": "2027-01-15"})
    res = evaluate(parse_npm_audit(NPM), a, today=TODAY)
    assert res.failing == [] and [x.package for x in res.waived] == ["lodash"]


def test_an_expired_entry_fails_the_build_even_when_nothing_matches_it():
    with pytest.raises(AllowlistError, match="expired"):
        allow({"id": "CVE-2020-1", "reason": "old", "expires": "2026-12-19"})


def test_entries_need_reason_and_a_near_expiry():
    with pytest.raises(AllowlistError, match="reason"):
        allow({"id": "CVE-1", "reason": "", "expires": "2027-01-01"})
    with pytest.raises(AllowlistError, match="90 days"):
        allow({"id": "CVE-1", "reason": "x", "expires": "2027-06-01"})
    with pytest.raises(AllowlistError, match="expires"):
        allow({"id": "CVE-1", "reason": "x"})


def test_cli_exit_codes(tmp_path, capsys):
    audit = tmp_path / "npm.json"
    audit.write_text(json.dumps(NPM))
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps({"entries": []}))
    assert main(["--kind", "npm", "--audit", str(audit), "--allowlist", str(ok), "--today", "2026-12-20"]) == 1
    assert "lodash" in capsys.readouterr().out
    waive = tmp_path / "waive.json"
    waive.write_text(json.dumps({"entries": [{"id": "lodash", "reason": "dev tool only", "expires": "2027-02-01"}]}))
    assert main(["--kind", "npm", "--audit", str(audit), "--allowlist", str(waive), "--today", "2026-12-20"]) == 0
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps({"entries": [{"id": "x", "reason": "r", "expires": "2026-01-01"}]}))
    assert main(["--kind", "npm", "--audit", str(audit), "--allowlist", str(stale), "--today", "2026-12-20"]) == 2
