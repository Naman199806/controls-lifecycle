"""Pure-Python checks: cursors, limits, JWT claims. No database."""
import base64
import json
from uuid import uuid4

import pytest

from store import StoreInvalidCursor
from store.pagination import DEFAULT_LIMIT, MAX_LIMIT, clamp_limit, decode_cursor, encode_cursor
from store.session import claims_json


def test_cursor_round_trip():
    k = str(uuid4())
    c = encode_cursor("device", [k])
    assert "=" not in c
    assert decode_cursor("device", c) == [k]


def test_none_cursor_is_first_page():
    assert decode_cursor("device", None) is None


@pytest.mark.parametrize("bad", ["", "not-base64!!", base64.urlsafe_b64encode(b"[1,2]").decode(),
                                 base64.urlsafe_b64encode(b'{"k":"device"}').decode()])
def test_bad_cursor(bad):
    with pytest.raises(StoreInvalidCursor) as e:
        decode_cursor("device", bad)
    assert e.value.code == "STORE_INVALID_CURSOR"
    assert e.value.details["list"] == "device"


def test_cursor_from_other_list_rejected():
    c = encode_cursor("plant", [str(uuid4())])
    with pytest.raises(StoreInvalidCursor):
        decode_cursor("device", c)


def test_clamp_limit():
    assert clamp_limit(None) == DEFAULT_LIMIT
    assert clamp_limit(0) == 1
    assert clamp_limit(-5) == 1
    assert clamp_limit(10) == 10
    assert clamp_limit(MAX_LIMIT + 1) == MAX_LIMIT


def test_claims_json():
    u, t = uuid4(), uuid4()
    c = json.loads(claims_json(u, t))
    assert c == {"sub": str(u), "role": "authenticated", "tenant_id": str(t)}


def test_unknown_source_kind_rejected_before_sql():
    import pytest

    from store import extractions
    from store.errors import StoreInvalidInput

    class NoDb:  # any database access would fail the test
        tenant_id = "t"

        @property
        def conn(self):
            raise AssertionError("database touched")

    with pytest.raises(StoreInvalidInput) as e:
        extractions.propose(NoDb(), source_kind="photo", target_table="device", payload={},
                             confidence=0.5)
    assert "nameplate_photo" in e.value.details["allowed"]


def test_source_kinds_match_migration_check_constraint():
    import re
    from pathlib import Path

    from store.extractions import SOURCE_KINDS

    # The newest migration that (re)defines the constraint wins (0002 created it, 0005 widened it).
    migrations = sorted((Path(__file__).resolve().parents[3] / "db" / "migrations").glob("0*.sql"))
    blocks = [m.group(1) for f in migrations
              for m in re.finditer(r"check \(source_kind in \(([^)]*)\)\)", f.read_text(encoding="utf-8"))]
    assert set(re.findall(r"'([a-z0-9_]+)'", blocks[-1])) == set(SOURCE_KINDS)
    assert "web_page" in SOURCE_KINDS


def test_evidence_kinds_match_migration_check_constraint():
    import re
    from pathlib import Path

    from store.extractions import EVIDENCE_KINDS

    sql = (Path(__file__).resolve().parents[3] / "db" / "migrations"
           / "0002_machine_first_and_provenance.sql").read_text()
    block = re.search(r"kind\s+text not null check \(kind in \(([^)]*)\)\)", sql).group(1)
    assert set(re.findall(r"'([a-z0-9_]+)'", block)) == set(EVIDENCE_KINDS)


def test_unknown_evidence_kind_rejected_before_sql():
    import pytest

    from store import extractions
    from store.errors import StoreInvalidInput
    from store.models import EvidenceIn

    class NoDb:
        tenant_id = "t"

        @property
        def conn(self):
            raise AssertionError("database touched")

    with pytest.raises(StoreInvalidInput):
        extractions.propose(NoDb(), source_kind="l5x", target_table="device", payload={},
                            confidence=0.5, evidence=[EvidenceIn("photo", {})])


def test_device_sources_match_migrations():
    from store.devices import DEVICE_SOURCES
    import re
    from pathlib import Path

    migs = sorted((Path(__file__).resolve().parents[3] / "db" / "migrations").glob("0*.sql"))
    latest = None
    for m in migs:
        text = m.read_text()
        # only the device table: its create-table block, then later `device_source_check` replacements
        create = re.search(r"create table device \((.*?)\n\);", text, re.S)
        blocks = re.findall(r"check \(source in \(([^)]*)\)\)", create.group(1)) if create else []
        blocks += re.findall(r"device_source_check\s+check \(source in \(([^)]*)\)\)", text)
        for block in blocks:
            latest = set(re.findall(r"'([a-z0-9_]+)'", block))
    assert latest == set(DEVICE_SOURCES)


def test_document_kinds_match_migrations():
    from store.documents import KINDS
    import re
    from pathlib import Path

    migs = sorted((Path(__file__).resolve().parents[3] / "db" / "migrations").glob("0*.sql"))
    latest = None
    for m in migs:
        for block in re.findall(r"check \(kind in \('l5x'([^)]*)\)\)", m.read_text()):
            latest = set(re.findall(r"'([a-z0-9_]+)'", "'l5x'" + block))
    assert latest == set(KINDS)
