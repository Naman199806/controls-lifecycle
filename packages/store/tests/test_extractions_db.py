"""store.extractions pending queue filtered by kind (brief 69), against a real Postgres with RLS.

Skipped when no database is available. The database is shared by the whole session, so these tests
look only at their own rows and at count deltas.
"""
from __future__ import annotations

import pytest

from store import EvidenceIn, StoreInvalidCursor, extractions
from store.errors import StoreInvalidInput

LIFECYCLE = ("web_page", "lifecycle_record")
ASSET = ("asset_register", "machine")
MANUAL = ("manual_pdf", "machine_spare_part")


def _propose(s, pair, **payload):
    return extractions.propose(s, source_kind=pair[0], target_table=pair[1], payload={"n": 1, **payload},
                               confidence=0.8, evidence=[EvidenceIn("text_span", {"row": 1}, "row text")])


def _all_pages(s, **kw):
    out, cursor = [], None
    while True:
        page = extractions.list_pending(s, cursor=cursor, limit=2, **kw)
        out += page.items
        cursor = page.next_cursor
        if cursor is None:
            return out


def test_kinds_filter_and_keyset_pagination_per_kind(a):
    with a() as s:
        mine = {pair: [_propose(s, pair).id for _ in range(3)] for pair in (LIFECYCLE, ASSET, MANUAL)}
        other = _propose(s, ("nameplate_photo", "device")).id
        for pair, ids in mine.items():
            got = _all_pages(s, kinds=[pair])
            assert all((x.source_kind, x.target_table) == pair for x in got)
            assert set(ids) <= {x.id for x in got}
            assert len({x.id for x in got}) == len(got)          # no duplicates across pages
            assert [x.id for x in got] == sorted(x.id for x in got)
            assert all(x.evidence and x.evidence[0].excerpt == "row text" for x in got if x.id in ids)
        both = {x.id for x in _all_pages(s, kinds=[ASSET, MANUAL])}
        assert set(mine[ASSET] + mine[MANUAL]) <= both and not set(mine[LIFECYCLE]) & both
        assert other not in both
        assert other in {x.id for x in _all_pages(s)}           # no filter: every pending row
        # `only` keeps working for existing callers
        assert set(mine[LIFECYCLE]) <= {x.id for x in _all_pages(s, only=LIFECYCLE)}


def test_a_cursor_from_one_kind_is_refused_for_another(a):
    with a() as s:
        for _ in range(3):
            _propose(s, ASSET)
        cursor = extractions.list_pending(s, limit=1, kinds=[ASSET]).next_cursor
        assert cursor
        with pytest.raises(StoreInvalidCursor):
            extractions.list_pending(s, cursor=cursor, limit=1, kinds=[MANUAL])
        with pytest.raises(StoreInvalidCursor):
            extractions.list_pending(s, cursor=cursor, limit=1)
        # The same set of kinds in another order is the same list.
        cursor2 = extractions.list_pending(s, limit=1, kinds=[ASSET, MANUAL]).next_cursor
        extractions.list_pending(s, cursor=cursor2, limit=1, kinds=[MANUAL, ASSET])


def test_count_pending_by_kind_and_tenant_isolation(a, b):
    with a() as s:
        before = extractions.count_pending(s, [LIFECYCLE, ASSET, MANUAL])
        x = _propose(s, ASSET)
        _propose(s, MANUAL)
        _propose(s, MANUAL)
        _propose(s, ("nameplate_photo", "device"))
        after = extractions.count_pending(s, [LIFECYCLE, ASSET, MANUAL])
        assert after[ASSET] - before.get(ASSET, 0) == 1
        assert after[MANUAL] - before.get(MANUAL, 0) == 2
        assert after.get(LIFECYCLE, 0) == before.get(LIFECYCLE, 0)
        assert ("nameplate_photo", "device") not in after
        extractions.reject(s, x.id, s.user_id, reason="no")
        assert extractions.count_pending(s, [ASSET]).get(ASSET, 0) == after[ASSET] - 1
    with b() as s:
        theirs = extractions.count_pending(s, [ASSET, MANUAL])
        _propose(s, ASSET)
        assert extractions.count_pending(s, [ASSET])[ASSET] == theirs.get(ASSET, 0) + 1
        assert x.id not in {i.id for i in _all_pages(s, kinds=[ASSET])}
    with a() as s:
        assert extractions.count_pending(s, [ASSET]).get(ASSET, 0) == after[ASSET] - 1

