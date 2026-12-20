"""Brief 286: the sample-plant seed file names the same separate demo tenant that scripts/seed_demo.py creates."""
import json
import re
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SEED = json.loads((REPO / "demo" / "sample_plant.json").read_text(encoding="utf-8"))
_NS = uuid.UUID("6f1c3d1e-37de-4a5e-9d00-000000000037")  # same namespace as scripts/seed_demo.py


def test_seed_tenant_is_the_demo_tenant_seed_demo_creates():
    assert SEED["tenant_id"] == str(uuid.uuid5(_NS, "demo-tenant"))
    source = (REPO / "scripts" / "seed_demo.py").read_text(encoding="utf-8")
    assert 'uuid.UUID("6f1c3d1e-37de-4a5e-9d00-000000000037")' in source
    assert re.search(r'DEMO_TENANT_ID = uuid\.uuid5\(_NS, "demo-tenant"\)', source)


def test_seed_says_sample_plant_and_has_two_lines_and_the_story():
    assert SEED["label"] == "Sample plant"
    assert "sample data" in SEED["tenant_name"]
    assert len(SEED["lines"]) == 2
    assert [b["id"] for b in SEED["beats"]] == ["jam", "voice-fix", "minutes-back", "weekly-review"]
    assert SEED["weeks_of_recovery"] == 3
