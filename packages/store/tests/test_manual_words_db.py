"""store.manual_words against a real Postgres with RLS (brief 356). Skipped when no database is available."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import StoreNotFound, documents, manual_words, service_session

PAGES = [{"n": 1, "lines": ["Clamp does not close"]}]


def manual(s, *, read_for_a_machine=False):
    doc = documents.create(s, "manual", "SAMPLE.pdf", uuid.uuid4().hex * 2, 10, f"ref-{uuid.uuid4().hex}")
    if read_for_a_machine:
        plant = s.conn.execute(text("insert into plant (tenant_id, name) values (:t, :n) returning id"),
                               {"t": s.tenant_id, "n": uuid.uuid4().hex}).scalar_one()
        line = s.conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'SAMPLE') "
                                   "returning id"), {"t": s.tenant_id, "p": plant}).scalar_one()
        machine = s.conn.execute(text("insert into machine (tenant_id, line_id, name) values (:t, :l, 'SAMPLE') "
                                      "returning id"), {"t": s.tenant_id, "l": line}).scalar_one()
        s.conn.execute(text("insert into machine_manual (tenant_id, machine_id, document_id, page_count, pages_read, "
                            "text_pages) values (:t, :m, :d, 1, 1, 1)"),
                       {"t": s.tenant_id, "m": machine, "d": doc.id})
    return doc


def test_saved_words_are_loaded_in_their_version_only(a):
    with a() as s:
        doc = manual(s)
        manual_words.save(s, doc.id, "v1", PAGES)
        assert manual_words.load(s, [doc.id], "v1") == {doc.id: PAGES}
        assert manual_words.load(s, [doc.id], "v2") == {} and manual_words.load(s, [], "v1") == {}
        manual_words.save(s, doc.id, "v2", PAGES)                       # worked out again: replaced
        assert manual_words.load(s, [doc.id], "v1") == {} and doc.id in manual_words.load(s, [doc.id], "v2")
        manual_words.save(s, doc.id, "v2", None)                        # unreadable: nothing to load
        assert manual_words.load(s, [doc.id], "v2") == {}


def test_no_company_reads_or_writes_anothers_words(a, b):
    with a() as s:
        doc = manual(s)
        manual_words.save(s, doc.id, "v1", PAGES)
    with b() as s:
        assert manual_words.load(s, [doc.id], "v1") == {}
        assert s.conn.execute(text("select count(*) from manual_words")).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            manual_words.save(s, doc.id, "v1", PAGES)
    with pytest.raises(DBAPIError):                                     # past the store: RLS refuses it too
        with b() as s:
            s.conn.execute(text("insert into manual_words (document_id, tenant_id, version) values (:d, :t, 'v1')"),
                           {"t": s.tenant_id, "d": doc.id})


def test_backlog_lists_manuals_without_current_words(a, engine):
    with a() as s:
        old, done, broken = (manual(s, read_for_a_machine=True) for _ in range(3))
        not_a_manual = manual(s)
        manual_words.save(s, done.id, "v9", PAGES)
        manual_words.save(s, broken.id, "v9", None)

    def waiting():
        with service_session(engine) as s:
            return {w.document_id for w in manual_words.backlog(s, "v9", 500)}

    got = waiting()
    assert old.id in got and not {done.id, broken.id, not_a_manual.id} & got
    with a() as s:
        s.conn.execute(text("update manual_words set tried_at = now() - interval '2 days' where document_id = :d"),
                       {"d": broken.id})
    assert broken.id in waiting()                                       # tried again the next day
