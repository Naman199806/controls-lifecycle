"""store.public_lookup (brief 80): read-only lookups on the shared catalog for the free public page.

Unit checks run without a database; the rest use the Postgres fixtures from conftest (skip without one).
Synthetic catalog numbers (PL80-...) only, so the shared session database stays independent of other tests.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

import store.catalog as catalog
import store.public_lookup as pl
from store.errors import StoreInvalidInput

SRC = "https://vendor.example.com/lifecycle/pl80"
OLD_SRC = "https://vendor.example.com/lifecycle/pl80-old"
SUCC_SRC = "https://vendor.example.com/migration/pl80"
RA = "Rockwell Automation"


class NoDb:
    """A session that fails if any SQL runs: validation must happen first."""

    @property
    def conn(self):
        raise AssertionError("SQL ran before validation")


@pytest.mark.parametrize("raw", ["", "   ", "X" * (pl.MAX_QUERY_LENGTH + 1)])
def test_lookup_rejects_blank_or_long_input_before_sql(raw):
    with pytest.raises(StoreInvalidInput) as e:
        pl.lookup(NoDb(), raw)
    assert e.value.code == "STORE_INVALID_INPUT"


def test_module_reads_only_shared_catalog_tables():
    """No tenant table is ever named in this module's SQL (machine, device, extraction, evidence...)."""
    src = Path(pl.__file__).read_text(encoding="utf-8")
    tables = set(re.findall(r"\b(?:from|join)\s+([a-z_]+)\b(?!\s*\()", src, flags=re.IGNORECASE))
    tables -= {"__future__", "dataclasses", "contextlib", "collections", "datetime", "uuid", "typing",
               "parser", "sqlalchemy", "_sql", "errors", "session", "catalog"}
    assert tables and tables <= pl.CATALOG_TABLES, tables
    assert pl.CATALOG_TABLES == {"catalog_part", "manufacturer", "lifecycle_record", "successor_link"}


# --------------------------------------------------------------------------- database


@pytest.fixture(scope="module")
def seeded(engine):
    """PL80-CPU1 (two records, newest wins), its series B, a successor with a source and one without,
    PL80-IO8 at two manufacturers, and PL80-DRAFT with no lifecycle record (not confirmed)."""
    from store import service_session
    with service_session(engine) as s:
        catalog.record_lifecycle(s, manufacturer=RA, catalog_number="PL80-CPU1", status="active_mature",
                                 source_url=OLD_SRC)
        s.conn.execute(text("update lifecycle_record set checked_on = date '2024-01-01' where source_url = :u"),
                       {"u": OLD_SRC})
        rec = catalog.record_lifecycle(s, manufacturer=RA, catalog_number="PL80-CPU1", status="discontinued",
                                       source_url=SRC, last_time_buy=date(2025, 6, 30),
                                       end_of_service=date(2030, 6, 30))
        catalog.record_lifecycle(s, manufacturer=RA, catalog_number="PL80-CPU1/B", status="end_of_life",
                                 source_url=SRC + "/b")
        succ = catalog.ensure_part(s, RA, "PL80-CPU2")
        catalog.record_lifecycle(s, manufacturer=RA, catalog_number="PL80-CPU2", status="active",
                                 source_url=SRC + "/cpu2")
        catalog.link_successor(s, from_part_id=rec.catalog_part_id, to_part_id=succ, kind="needs_migration",
                               source_url=SUCC_SRC)
        unsourced = catalog.ensure_part(s, RA, "PL80-CPU9")
        s.conn.execute(text("insert into successor_link (from_part_id, to_part_id, kind) values (:f, :t, 'drop_in')"),
                       {"f": rec.catalog_part_id, "t": unsourced})
        catalog.record_lifecycle(s, manufacturer=RA, catalog_number="PL80-IO8", status="active", source_url=SRC)
        catalog.record_lifecycle(s, manufacturer="Siemens", catalog_number="PL80-IO8", status="unknown",
                                 source_url=SRC + "/siemens")
        catalog.ensure_part(s, RA, "PL80-DRAFT")
    return engine


def _lookup(engine, raw):
    with pl.public_session(engine) as s:
        return pl.lookup(s, raw)


def test_hit_returns_newest_confirmed_fact_with_source(seeded):
    got = _lookup(seeded, "PL80-CPU1")
    base = [p for p in got if p.series is None]
    assert len(base) == 1
    p = base[0]
    assert (p.manufacturer, p.catalog_number, p.status) == (RA, "PL80-CPU1", "discontinued")
    assert p.source_url == SRC
    assert p.last_time_buy == date(2025, 6, 30) and p.end_of_service == date(2030, 6, 30)
    assert isinstance(p.checked_on, date)


def test_input_is_normalized_and_series_narrows(seeded):
    got = _lookup(seeded, "  pl80-cpu1 / b ")
    assert [(p.catalog_number, p.series) for p in got] == [("PL80-CPU1", "B"), ("PL80-CPU1", None)]
    assert got[0].status == "end_of_life"
    other = _lookup(seeded, "PL80-CPU1/C")
    assert [(p.catalog_number, p.series) for p in other] == [("PL80-CPU1", None)]


def test_no_series_returns_every_series(seeded):
    got = _lookup(seeded, "PL80-CPU1")
    assert {p.series for p in got} == {None, "B"}


def test_only_sourced_successors_with_their_status(seeded):
    p = next(p for p in _lookup(seeded, "PL80-CPU1") if p.series is None)
    assert [(r.catalog_number, r.kind, r.source_url, r.status) for r in p.replacements] == [
        ("PL80-CPU2", "needs_migration", SUCC_SRC, "active")]
    assert p.replacements[0].manufacturer == RA


def test_same_number_at_two_manufacturers(seeded):
    got = _lookup(seeded, "pl80-io8")
    assert [(p.manufacturer, p.status) for p in got] == [(RA, "active"), ("Siemens", "unknown")]


def test_part_without_confirmed_lifecycle_is_a_miss(seeded):
    assert _lookup(seeded, "PL80-DRAFT") == []
    assert _lookup(seeded, "PL80-NOPE") == []


def test_public_session_is_read_only(seeded):
    with pytest.raises(DBAPIError, match="read-only"):
        with pl.public_session(seeded) as s:
            s.conn.execute(text("insert into manufacturer (name) values ('PL80 Writer')"))
