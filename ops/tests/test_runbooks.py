"""Brief 279: the 10 pilot runbooks are complete, point at real endpoints, and every one has a game-day drill."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNBOOKS = sorted((ROOT / "docs" / "runbooks" / "incidents").glob("*.md"))
REQUIRED = ["## Symptom", "## Detect", "## Checks", "## Fixes", "## Escalate"]
DRILL_FILES = [ROOT / "services" / "api" / "tests" / "test_gameday.py", ROOT / "ops" / "tests" / "test_gameday_checker.py"]
OPENAPI = json.loads((ROOT / "contracts" / "openapi.json").read_text(encoding="utf-8"))["paths"]


def scenario(text: str) -> str:
    m = re.search(r"^Game-day scenario: `([a-z_]+)`", text, re.M)
    assert m, "missing 'Game-day scenario: `key`' line"
    return m.group(1)


def test_there_are_ten():
    assert len(RUNBOOKS) == 10


def test_every_runbook_has_the_sections_numbered_checks_and_fixes():
    for rb in RUNBOOKS:
        text = rb.read_text(encoding="utf-8")
        for h in REQUIRED:
            assert h in text, f"{rb.name} lacks {h}"
        checks = text.split("## Checks")[1].split("## Fixes")[0]
        fixes = text.split("## Fixes")[1].split("## Escalate")[0]
        assert len(re.findall(r"^\d\.", checks, re.M)) >= 3, f"{rb.name}: fewer than 3 checks"
        assert len(re.findall(r"^\d\.", fixes, re.M)) >= 3, f"{rb.name}: fewer than 3 fixes"


def test_scenario_keys_are_unique_and_each_has_a_drill():
    keys = [scenario(rb.read_text(encoding="utf-8")) for rb in RUNBOOKS]
    assert len(set(keys)) == len(keys)
    drills = "\n".join(f.read_text(encoding="utf-8") for f in DRILL_FILES)
    for k in keys:
        assert f"def test_drill_{k}(" in drills, f"no game-day drill for {k}"


def test_every_endpoint_named_in_a_runbook_exists():
    pat = re.compile(r"`(?:(GET|POST|PUT|DELETE) )(/[A-Za-z0-9_/{}.\-]+)`")
    for rb in RUNBOOKS:
        for method, path in pat.findall(rb.read_text(encoding="utf-8")):
            norm = re.sub(r"\{[^}]+\}", "{}", path)
            ok = any(re.sub(r"\{[^}]+\}", "{}", p) == norm and method.lower() in ops for p, ops in OPENAPI.items())
            assert ok, f"{rb.name}: {method} {path} is not in contracts/openapi.json"


def test_runbooks_hold_no_secrets_or_real_names():
    for rb in RUNBOOKS:
        text = rb.read_text(encoding="utf-8")
        assert not re.search(r"eyJ[A-Za-z0-9_-]{10,}|password\s*=|@[a-z0-9-]+\.(com|net|org)\b", text), rb.name
