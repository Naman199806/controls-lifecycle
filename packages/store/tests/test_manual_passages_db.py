"""store.manual_passages against a real Postgres with RLS (brief 355). Skipped when no database is available."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import StoreNotFound, documents, manual_passages
from store.errors import StoreInvalidInput
from store.manual_passages import PassageRow


def manual(s):
    return documents.create(s, "manual", "SAMPLE.pdf", uuid.uuid4().hex * 2, 10, f"ref-{uuid.uuid4().hex}")


ROWS = [PassageRow(1, 1, "Clamp does not close", [1.0, 0.0]), PassageRow(2, 4, "Grease the gear", [0.0, 1.0]),
        PassageRow(3, 1, "nothing to point at", [0.0, 0.0])]


def test_nearest_passages_of_the_asked_documents_only(a):
    with a() as s:
        doc, other = manual(s), manual(s)
        assert manual_passages.replace(s, doc.id, "m1", ROWS) == 2        # the zero vector is left out
        manual_passages.replace(s, other.id, "m1", ROWS[:1])
        got = manual_passages.near(s, [doc.id], "m1", [0.9, 0.1], min_similarity=0.5)
        assert [(p.document_id, p.page, p.line) for p in got] == [(doc.id, 1, 1)] and got[0].similarity > 0.9
        assert manual_passages.near(s, [doc.id], "m2", [1.0, 0.0], min_similarity=0.0) == []       # another model
        assert manual_passages.near(s, [doc.id], "m1", [1.0, 0.0, 0.0], min_similarity=0.0) == []  # another size
        assert manual_passages.near(s, [], "m1", [1.0, 0.0], min_similarity=0.0) == []
        assert manual_passages.replace(s, doc.id, "m1", ROWS[1:2]) == 1   # reading again replaces
        assert [p.page for p in manual_passages.near(s, [doc.id], "m1", [1.0, 1.0], min_similarity=0.0)] == [2]
        with pytest.raises(StoreInvalidInput):
            manual_passages.replace(s, doc.id, "m1", ROWS[:1] * (manual_passages.MAX_ROWS + 1))


def test_no_company_reads_or_writes_anothers_passages(a, b):
    with a() as s:
        doc = manual(s)
        manual_passages.replace(s, doc.id, "m1", ROWS[:1])
    with b() as s:
        assert manual_passages.near(s, [doc.id], "m1", [1.0, 0.0], min_similarity=0.0) == []
        assert s.conn.execute(text("select count(*) from manual_passage")).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            manual_passages.replace(s, doc.id, "m1", ROWS[:1])
    with pytest.raises(DBAPIError):                                   # past the store: RLS refuses it too
        with b() as s:
            s.conn.execute(text("insert into manual_passage (tenant_id, document_id, model, page, line, text, embedding) "
                                "values (:t, :d, 'm1', 9, 0, 'x', '[1,0]')"), {"t": s.tenant_id, "d": doc.id})
