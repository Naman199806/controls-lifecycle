"""The field guide's claims are tested: every test it cites exists, and the ports it states match the sibling guides."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3].parent
GUIDE = (ROOT / "docs/connect/field-guide.md").read_text(encoding="utf-8")
TESTS = "\n".join(p.read_text(encoding="utf-8") for p in (Path(__file__).parent).glob("test_*.py"))


def test_every_test_the_guide_cites_exists():
    cited = set(re.findall(r"`(test_[a-z0-9_]+)`", GUIDE))
    assert len(cited) >= 15
    missing = [c for c in cited if f"def {c}(" not in TESTS]
    assert missing == []


def test_every_numbered_claim_in_the_guide_has_a_row_in_the_table():
    used = {int(n) for n in re.findall(r"\(claim (\d+)\)", GUIDE)}
    rows = {int(n) for n in re.findall(r"^\| (\d+) \|", GUIDE, re.M)}
    assert used <= rows and rows == set(range(1, 12))


def test_ports_agree_with_the_per_source_guides():
    assert "4840" in GUIDE and "4840" in (ROOT / "docs/connect/opcua.md").read_text(encoding="utf-8")
    mq = (ROOT / "docs/connect/mqtt.md").read_text(encoding="utf-8")
    assert "8883" in GUIDE and "8883" in mq and "1883" in GUIDE and "1883" in mq
    assert "443" in GUIDE and "443" in (ROOT / "docs/connect/collector.md").read_text(encoding="utf-8")
    assert "inbound" in GUIDE.lower() and "outbound" in GUIDE.lower()
