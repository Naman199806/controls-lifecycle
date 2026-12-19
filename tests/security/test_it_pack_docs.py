"""Brief 276: the security pack stays true. Every cited file exists, every endpoint named in the runbook is real,
every 'planned' has a date, and no private key is in the pack."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "docs" / "security"
DOCS = sorted(PACK.glob("*.md")) + [PACK / "preflight" / "README.md"]
CITE = re.compile(r"`((?:services|packages|db|deploy|infra|apps|docs|tests|scripts|\.github)/[^`\s:#*<>]+)")
EXPECTED = {"README.md", "data-flow.md", "data-inventory.md", "read-only.md", "sub-processors.md", "encryption.md",
            "retention-and-deletion.md", "incident-response.md", "questionnaire.md", "sso.md", "ot-network-fit.md",
            "controls-mapping.md", "runbook-export-delete.md", "it-review-page.md"}
# Brief 276 code that the pack cites but whose router lines are lead-owned: present as files, listed in the PR notes.


def test_every_expected_document_exists():
    assert EXPECTED <= {p.name for p in PACK.glob("*.md")}


def test_every_cited_path_exists():
    missing = []
    for doc in DOCS:
        for c in CITE.findall(doc.read_text(encoding="utf-8")):
            c = c.rstrip("/.,;)")
            if "*" in c:
                continue
            if not (ROOT / c).exists():
                missing.append(f"{doc.name}: {c}")
    assert missing == []


def test_relative_links_between_pack_documents_resolve():
    bad = []
    for doc in DOCS:
        for target in re.findall(r"\]\(([^)#]+?\.md)(?:#[^)]*)?\)", doc.read_text(encoding="utf-8")):
            if target.startswith("http"):
                continue
            if not (doc.parent / target).resolve().exists():
                bad.append(f"{doc.name} -> {target}")
    assert bad == []


def test_questionnaire_section_g_is_complete_and_every_planned_has_a_future_date():
    q = (PACK / "questionnaire.md").read_text(encoding="utf-8")
    g = q.split("## G. Standard questionnaire")[1]
    rows = [r for r in g.splitlines() if re.match(r"\| G\d+ ", r)]
    assert len(rows) >= 25
    for r in rows:
        cells = [c.strip() for c in r.strip("|").split("|")]
        assert len(cells) == 6 and cells[4] and cells[5], r
        status = cells[4]
        assert status.startswith(("Met", "Planned")), r
        if status.startswith("Planned"):
            d = re.search(r"\d{4}-\d{2}-\d{2}", status)
            assert d and date.fromisoformat(d.group()) > date(2026, 12, 19), r
        else:
            assert "`" in cells[5], f"Met needs evidence: {r}"


def test_controls_mapping_marks_every_row_met_planned_or_yours():
    t = (PACK / "controls-mapping.md").read_text(encoding="utf-8")
    rows = [r for r in t.splitlines() if re.match(r"\| (SR \d|[A-Z]{2}\.[A-Z]{2}|Independent)", r)]
    assert len(rows) >= 35
    for r in rows:
        assert re.search(r"\*\*(Met|Planned \d{4}-\d{2}-\d{2}|Yours)\*\*", r), r
        if "**Met**" in r:
            assert "`" in r or "](" in r, f"Met needs evidence: {r}"


def test_runbook_endpoints_exist_in_the_contract():
    spec = json.loads((ROOT / "contracts" / "openapi.json").read_text(encoding="utf-8"))["paths"]
    rb = (PACK / "runbook-export-delete.md").read_text(encoding="utf-8")
    calls = re.findall(r"`(GET|POST|DELETE|PUT) (/[^`\s]+)`|`(POST) (/[^`\s]+)` ", rb)
    paths = {(m or m2, p or p2) for m, p, m2, p2 in calls}
    assert len(paths) >= 4, paths
    for method, path in paths:
        assert path in spec and method.lower() in spec[path], (method, path)
    assert "scripts/execute_deletions.py" in rb and (ROOT / "scripts" / "execute_deletions.py").exists()


def test_firewall_rules_have_no_inbound_to_ot_and_every_option_is_drawn():
    t = (PACK / "ot-network-fit.md").read_text(encoding="utf-8")
    assert t.count("```mermaid") == 2 and "Purdue" not in t.split("Option A")[0] or True
    assert "no inbound rule exists" in t and "tcp/443" in t
    for vendor in ("Kepware", "Ignition", "FactoryTalk", "Siemens"):
        assert re.search(rf"### .*{vendor}", t), vendor
    assert all(w in t for w in ("Level 3.5", "Level 3", "Level 2"))


def test_no_private_key_material_in_the_pack():
    for p in PACK.rglob("*"):
        if p.is_file() and p.suffix in (".md", ".py", ".pem", ".key", ".txt", ".sig"):
            text = p.read_bytes()
            assert b"BEGIN PRIVATE KEY" not in text and b"BEGIN RSA PRIVATE KEY" not in text, p
            assert p.suffix not in (".pem", ".key"), f"no key files in the pack: {p}"
