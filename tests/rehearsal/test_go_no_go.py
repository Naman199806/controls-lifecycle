"""docs/pilot/go-no-go.md: every line is linked to its proof or says it is open, and what is linked exists."""
from __future__ import annotations

import re
from pathlib import Path

DOC = Path(__file__).resolve().parents[2] / "docs" / "pilot" / "go-no-go.md"
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


def rows():
    for line in DOC.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cells[0] not in ("Must be true",) and not set(cells[0]) <= set("-: "):
            yield cells


def test_every_line_has_its_proof_or_is_open():
    got = list(rows())
    assert len(got) >= 12
    for must, status, proof in got:
        assert status in ("Shown on a simulated plant", "Shown in tests", "Open"), must
        assert status == "Open" or LINK.search(proof), must


def test_what_is_linked_exists():
    missing = [t for t in LINK.findall(DOC.read_text(encoding="utf-8"))
               if not t.startswith("http") and not (DOC.parent / t).exists()]
    assert missing == []


def test_what_only_the_founder_can_do_is_listed():
    text = DOC.read_text(encoding="utf-8").lower()
    for word in ("release key", "code-signing certificate", "hosting", "tablet", "spanish", "real plant"):
        assert word in text, word
