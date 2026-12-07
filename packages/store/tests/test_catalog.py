"""store.catalog: service-role writes to lifecycle_record / successor_link, always with a source.

Unit checks run without a database; the rest use the Postgres fixtures from conftest (skip without Docker).
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

import store.catalog as catalog
from store import EvidenceIn, StoreInvalidTransition, extractions
from store.errors import StoreInvalidInput

MIGRATIONS = Path(__file__).resolve().parents[3] / "db" / "migrations"
URL = "https://vendor.example.com/lifecycle/1756-L61"


class NoDb:
    """A session that fails if any SQL runs: validation must happen first."""

    @property
    def conn(self):
        raise AssertionError("SQL ran before validation")


@pytest.mark.parametrize("url", [None, "", "   ", "ftp://x/y", "vendor.example.com/page"])
def test_record_lifecycle_requires_http_source_url(url):
    with pytest.raises(StoreInvalidInput) as e:
        catalog.record_lifecycle(NoDb(), manufacturer="Rockwell Automation", catalog_number="1756-L61",
                                 status="discontinued", source_url=url)
    assert e.value.code == "STORE_INVALID_INPUT" and e.value.details["field"] == "source_url"


def test_record_lifecycle_rejects_unknown_status():
    with pytest.raises(StoreInvalidInput):
        catalog.record_lifecycle(NoDb(), manufacturer="Rockwell Automation", catalog_number="1756-L61",
                                 status="obsolete", source_url=URL)


def test_link_successor_requires_source_and_known_kind():
    a, b = uuid.uuid4(), uuid.uuid4()
    with pytest.raises(StoreInvalidInput):
        catalog.link_successor(NoDb(), from_part_id=a, to_part_id=b, kind="needs_migration", source_url="")
    with pytest.raises(StoreInvalidInput):
        catalog.link_successor(NoDb(), from_part_id=a, to_part_id=b, kind="compatible", source_url=URL)
    with pytest.raises(StoreInvalidInput):
        catalog.link_successor(NoDb(), from_part_id=a, to_part_id=a, kind="needs_migration", source_url=URL)


def _check_values(table_sql: str, column: str) -> set[str]:
    m = re.search(rf"{column}\s+text not null check \({column} in \(([^)]*)\)\)", table_sql)
    return set(re.findall(r"'([a-z_]+)'", m.group(1)))


def test_status_and_kind_sets_match_migration():
    sql = (MIGRATIONS / "0001_core_schema.sql").read_text(encoding="utf-8")
    lc = re.search(r"create table lifecycle_record \((.*?)\n\);", sql, re.S).group(1)
    sl = re.search(r"create table successor_link \((.*?)\n\);", sql, re.S).group(1)
    assert _check_values(lc, "status") == catalog.LIFECYCLE_STATUSES
    assert _check_values(sl, "kind") == catalog.SUCCESSOR_KINDS


def test_reject_reason_length_checked_before_sql():
    with pytest.raises(StoreInvalidInput):
        extractions.reject(NoDb(), uuid.uuid4(), uuid.uuid4(), reason="x" * 1001)


# --------------------------------------------------------------------------- database


def test_record_lifecycle_and_successors(svc, a):
    with svc() as s:
        rec = catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number="1756-L61/B",
                                       status="discontinued", source_url=URL)
        again = catalog.ensure_part(s, "Rockwell Automation", "1756-L61/B")
        succ = catalog.ensure_part(s, "Rockwell Automation", "1756-L81E")
        link = catalog.link_successor(s, from_part_id=rec.catalog_part_id, to_part_id=succ,
                                      kind="needs_migration", source_url=URL)
        relink = catalog.link_successor(s, from_part_id=rec.catalog_part_id, to_part_id=succ,
                                        kind="needs_program_change", source_url=URL)
        assert catalog.get_lifecycle(s, rec.id).source_url == URL
    assert again == rec.catalog_part_id
    assert rec.status == "discontinued" and rec.source_url == URL
    assert relink.id == link.id and relink.kind == "needs_program_change"
    with a() as s:  # tenants read the shared catalog
        row = s.conn.execute(text("select status, source_url from lifecycle_record where id = :i"),
                             {"i": rec.id}).one()
        assert tuple(row) == ("discontinued", URL)


def test_tenants_cannot_write_catalog(a):
    with pytest.raises(Exception):
        with a() as s:
            catalog.ensure_manufacturer(s, "Siemens")


def test_web_page_proposal_reject_keeps_reason(a, tenants):
    reviewer = tenants[0].user_id
    with a() as s:
        x = extractions.propose(s, source_kind="web_page", target_table="lifecycle_record",
                                payload={"verified": True}, confidence=0.9, model="fake",
                                evidence=[EvidenceIn("text_span", {"url": URL}, "1756-L61 is discontinued."),
                                          EvidenceIn("url", {"url": URL})])
        assert [e.kind for e in x.evidence] == ["text_span", "url"]
        done = extractions.reject(s, x.id, reviewer, reason="wrong part family")
        assert done.status == "rejected" and done.review_reason == "wrong part family"
        assert extractions.get(s, x.id).review_reason == "wrong part family"
        with pytest.raises(StoreInvalidTransition):
            extractions.confirm(s, x.id, reviewer, target_id=uuid.uuid4())


def test_catalog_numbers_with_lifecycle_requires_manufacturer():
    with pytest.raises(StoreInvalidInput):
        catalog.catalog_numbers_with_lifecycle(NoDb(), " ")


def test_catalog_numbers_with_lifecycle(svc, a):
    with svc() as s:
        catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number="1756-ENBT/A",
                                 status="discontinued", source_url=URL)
        catalog.ensure_part(s, "Rockwell Automation", "1756-EN2T")  # a part with no lifecycle fact yet
        catalog.record_lifecycle(s, manufacturer="Siemens", catalog_number="6ES7 315-2AH14-0AB0",
                                 status="active_mature", source_url=URL)
        ra = catalog.catalog_numbers_with_lifecycle(s, "Rockwell Automation")
        si = catalog.catalog_numbers_with_lifecycle(s, "Siemens")
        none = catalog.catalog_numbers_with_lifecycle(s, "Mitsubishi Electric")
    assert "1756-ENBT" in ra and "1756-EN2T" not in ra
    assert "6ES7315-2AH14-0AB0" in si and "1756-ENBT" not in si
    assert none == set()
    with a() as s:  # tenants can read the shared catalog, so a tenant session works too
        assert "1756-ENBT" in catalog.catalog_numbers_with_lifecycle(s, "Rockwell Automation")
