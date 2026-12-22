"""Brief 321: the two documents a plant's IT reads before a pilot stay true. Every cited file exists, every claim
row names its proof, and the gaps stay listed as gaps."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "docs" / "pilot"
DOCS = (PILOT / "security-overview.md", PILOT / "security-questionnaire.md")
TOPS = "services|packages|db|deploy|infra|apps|docs|tests|scripts|contracts|eslint|\\.github"
CITE = re.compile(rf"`((?:(?:{TOPS})/[^`\s:#*<>]+)|CLAUDE\.md)(?:::\w+)?`")
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
#: Column headers that mean "this is where you check it".
PROOF = {"Evidence", "Proof", "Code", "Security information"}


def read(doc: Path) -> str:
    return doc.read_text(encoding="utf-8")


def rows(text: str):
    """(header cells, row cells) for every table row in the document."""
    header: list[str] = []
    for line in text.splitlines():
        if not line.startswith("|"):
            header = []
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not header:
            header = cells
        elif not all(set(c) <= set("-: ") for c in cells):
            yield header, cells


@pytest.mark.parametrize("doc", DOCS, ids=lambda d: d.name)
def test_every_cited_file_exists(doc):
    text = read(doc)
    cited = [c.rstrip("/.") for c in CITE.findall(text)]
    assert len(cited) >= 30, "the document must point at its proof"
    missing = [c for c in cited if not (ROOT / c).exists()]
    missing += [t for t in LINK.findall(text) if not t.startswith("http") and not (doc.parent / t).exists()]
    assert missing == []


def test_a_cited_file_that_is_removed_is_caught():
    assert [c for c in CITE.findall("`services/api/src/api/gone.py`") if not (ROOT / c).exists()]


@pytest.mark.parametrize("doc", DOCS, ids=lambda d: d.name)
def test_every_claim_row_names_its_proof(doc):
    bare = []
    for header, cells in rows(read(doc)):
        at = [i for i, h in enumerate(header) if h in PROOF]
        if not at:
            continue
        status = cells[header.index("Status")] if "Status" in header else "Yes"
        proof = cells[at[0]]
        if status.startswith(("Yes", "Partial")) and not (CITE.search(proof) or LINK.search(proof)):
            bare.append(cells[:2])
    assert bare == []


def test_the_gaps_are_still_listed_as_gaps():
    q = read(PILOT / "security-questionnaire.md")
    status = {c[0]: c[2] for h, c in rows(q) if "Status" in h}
    for row in ("A1", "A2", "A3", "A4", "C2", "C3"):                 # certifications, pen test, SAML, enforced MFA
        assert status[row] == "Not yet", row
    overview = read(PILOT / "security-overview.md")
    assert "no security certification" in overview
    assert "SAML" in overview and "MFA is not enforced" in overview


def test_nothing_from_before_the_gaps_closed_is_still_said():
    for doc in DOCS:
        text = read(doc).lower()
        for stale in ("no self-service", "do not check `ai:use`", "not yet asset clean-up", "no auto-update",
                      "no industrial protocol", "server-side events table is not built", "planned in ci"):
            assert stale not in text, f"{doc.name}: {stale}"
