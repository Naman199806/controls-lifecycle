"""Brief 295: the ASVS self-check is complete and honest. Every row has a status and evidence, every Partial states its
gap, the doc is in the trust pack, and the CI workflow and allowlist are well formed."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASVS = ROOT / "docs" / "security" / "asvs.md"
CHAPTERS = [f"V{n}" for n in range(1, 15)]


def _rows():
    return [[c.strip() for c in r.strip().strip("|").split("|")] for r in ASVS.read_text(encoding="utf-8").splitlines()
            if re.match(r"\| V\d+(\.\d+)*(\.x)? ", r) or re.match(r"\| V\d+ [/a-zA-Z]", r)]


def test_every_chapter_has_rows_and_every_row_has_a_status_and_evidence():
    rows = _rows()
    assert len(rows) >= 45
    chapters = {re.match(r"V\d+", r[0]).group() for r in rows}
    assert set(CHAPTERS) <= chapters
    for r in rows:
        assert len(r) == 4, r
        assert r[2] in {"Pass", "Partial", "N/A"}, r
        assert r[3], r
        if r[2] == "Pass":
            assert "`" in r[3], f"Pass needs a cited file or test: {r}"


def test_partial_rows_say_what_is_missing_and_future_dates_are_in_the_future():
    for r in _rows():
        if r[2] == "Partial":
            assert len(r[3]) > 60, r
        for d in re.findall(r"\d{4}-\d{2}-\d{2}", r[3]):
            assert date.fromisoformat(d) > date(2026, 12, 19), r


def test_asvs_is_in_the_readme_index_and_the_trust_page_pack():
    assert "asvs.md" in (ROOT / "docs" / "security" / "README.md").read_text(encoding="utf-8")
    assert '"asvs.md"' in (ROOT / "apps" / "web" / "features" / "it-review" / "trust-content.ts").read_text(encoding="utf-8")


def test_security_workflow_and_allowlists_are_well_formed():
    wf = (ROOT / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")
    for needle in ("pip-audit", "npm audit", "trivy-action", "sbom-action", "security_gate", "exit-code: \"1\"",
                   "CRITICAL", "release"):
        assert needle in wf, needle
    allow = json.loads((ROOT / ".github" / "security-allowlist.json").read_text(encoding="utf-8"))
    assert isinstance(allow["entries"], list)
    for e in allow["entries"]:
        assert e["reason"] and date.fromisoformat(e["expires"]) >= date.today(), e
    assert (ROOT / ".trivyignore.yaml").exists()
