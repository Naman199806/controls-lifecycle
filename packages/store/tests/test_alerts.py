"""store.alerts validation and constants (no database)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from store.alerts import KINDS, AlertIn, _cursor, _decode, validate
from store.errors import StoreInvalidCursor, StoreInvalidInput

MIGRATION = Path(__file__).resolve().parents[3] / "db" / "migrations" / "0014_alerts.sql"


def a(**kw):
    base = dict(kind="spare_zero", subject="spare:x:1756-IB16", title="No spare", body="", new_value="0")
    base.update(kw)
    return AlertIn(**base)


def test_kinds_match_migration_check():
    sql = MIGRATION.read_text(encoding="utf-8")
    m = re.search(r"kind\s+text not null check \(kind in \(([^)]*)\)\)", sql)
    assert m and set(re.findall(r"'(\w+)'", m.group(1))) == KINDS


def test_valid_alert_passes():
    validate(a())
    validate(a(kind="lifecycle_change", source_url="https://vendor.example/notice"))


@pytest.mark.parametrize("bad,field", [
    (dict(kind="nope"), "kind"),
    (dict(subject=" "), "subject"),
    (dict(title=""), "title"),
    (dict(title="x" * 301), "title"),
    (dict(body="x" * 2001), "body"),
    (dict(new_value="x" * 101), "new_value"),
    (dict(source_url="ftp://x"), "source_url"),
    (dict(kind="lifecycle_change"), "source_url"),
])
def test_invalid_alert_names_the_field(bad, field):
    with pytest.raises(StoreInvalidInput) as e:
        validate(a(**bad))
    assert e.value.details["field"] == field


def test_cursor_round_trip_and_rejects_garbage():
    import uuid
    i = uuid.uuid4()
    assert _decode(_cursor(i)) == i
    for bad in ("x", "eyJrIjoid2Fsa2Rvd24iLCJ2IjoiMSJ9", ""):
        with pytest.raises(StoreInvalidCursor):
            _decode(bad)


def test_every_alert_table_has_rls():
    sql = MIGRATION.read_text(encoding="utf-8")
    tables = set(re.findall(r"create table (\w+)", sql))
    assert tables == {"alert_state", "alert", "alert_read", "alert_preference", "alert_digest"}
    for t in tables:
        assert re.search(rf"alter table {t} enable row level security", sql), t
        assert re.search(rf"create policy \w+ on {t}\b", sql), t
