"""store.suggestions (brief 154) against a real Postgres with RLS: one open card per finding, refresh and expiry
only touch open cards, accept and reject from open only, newest first, and tenant isolation. Skipped without a DB.
Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, plants, suggestions
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

NOW = datetime(2027, 1, 11, 6, 0, tzinfo=timezone.utc)
LATER = NOW + timedelta(days=21)


def card(key: str, kind="repeat_stop", title="Open a problem report: E-101 on Filler") -> suggestions.SuggestionIn:
    return suggestions.SuggestionIn(kind=kind, dedupe_key=f"{kind}:{key}", title=title,
                                    why="E-101 stopped Filler 3 times in the last 30 days.", rule="Repeat stop rule",
                                    action={"label": "Open an incident", "href": "/incidents/new?code=E-101"},
                                    citations=[{"ref": "downtime_event:1", "label": "Stop on Jan 2 08:00"}])


@pytest.fixture
def line(a):
    with a() as s:
        p = plants.create(s, f"Suggestions plant {uuid.uuid4().hex[:6]}")
        return lines.create(s, p.id, "Bottling line 3").id


def test_one_open_card_per_finding_and_refresh_keeps_it(a, line):
    with a() as s:
        r = suggestions.apply_sync(s, line, create=[card("m:E-101"), card("m:J-7")], refresh=[], expire=[],
                                   expires_at=LATER, now=NOW)
        assert (r.created, r.refreshed, r.expired) == (2, 0, 0)
        again = suggestions.apply_sync(s, line, create=[card("m:E-101")], refresh=[], expire=[],
                                       expires_at=LATER, now=NOW)
        assert again.created == 0                                     # the unique open index: no duplicate
        page = suggestions.list_page(s, line_id=line)
        assert sorted(x.dedupe_key for x in page.items) == ["repeat_stop:m:E-101", "repeat_stop:m:J-7"]
        first = next(x for x in page.items if x.dedupe_key.endswith("E-101"))
        assert first.line_name == "Bottling line 3" and first.citations[0]["ref"] == "downtime_event:1"
        later = NOW + timedelta(days=7)
        newer = suggestions.SuggestionIn(**{**card("m:E-101").__dict__, "why": "Now 4 times."})
        r = suggestions.apply_sync(s, line, create=[], refresh=[(first.id, newer)], expire=[],
                                   expires_at=later + timedelta(days=21), now=later)
        assert r.refreshed == 1
        got = suggestions.get(s, first.id)
        assert (got.why, got.last_seen_at, got.status) == ("Now 4 times.", later, "open")


def test_expire_accept_reject_and_quiet_rows(a, line):
    with a() as s:
        suggestions.apply_sync(s, line, create=[card("x:1"), card("x:2"), card("x:3", kind="spare_at_risk")],
                               refresh=[], expire=[], expires_at=LATER, now=NOW)
        by_key = {x.dedupe_key: x for x in suggestions.list_page(s, line_id=line).items}
        one, two, three = by_key["repeat_stop:x:1"], by_key["repeat_stop:x:2"], by_key["spare_at_risk:x:3"]
        assert suggestions.counts(s)["repeat_stop"] >= 2
        r = suggestions.apply_sync(s, line, create=[], refresh=[], expire=[(one.id, "No longer found in the records")],
                                   expires_at=LATER, now=NOW)
        assert r.expired == 1 and suggestions.get(s, one.id).expired_reason == "No longer found in the records"
        assert suggestions.get(s, one.id).status == "expired"
        done = suggestions.accept(s, two.id)
        assert done.status == "accepted" and done.decided_at is not None and done.decided_by is not None
        with pytest.raises(StoreInvalidTransition):
            suggestions.reject(s, two.id, reason="changed my mind")
        with pytest.raises(StoreInvalidInput):
            suggestions.reject(s, three.id, reason="   ")
        no = suggestions.reject(s, three.id, reason="  Already on order  ")
        assert (no.status, no.reject_reason) == ("rejected", "Already on order")
        # expiring a decided card does nothing
        assert suggestions.apply_sync(s, line, create=[], refresh=[], expire=[(two.id, "x")], expires_at=LATER,
                                      now=NOW).expired == 0
        sync = {x.dedupe_key: x.status for x in suggestions.for_sync(s, line, now=datetime.now(timezone.utc))}
        assert sync == {"repeat_stop:x:2": "accepted", "spare_at_risk:x:3": "rejected"}
        assert [x.id for x in suggestions.list_page(s, status="rejected", line_id=line).items] == [three.id]
        # an expired finding may be suggested again: a new open card
        assert suggestions.apply_sync(s, line, create=[card("x:1")], refresh=[], expire=[], expires_at=LATER,
                                      now=NOW).created == 1


def test_pagination_newest_first(a, line):
    with a() as s:
        suggestions.apply_sync(s, line, create=[card(f"p:{i}") for i in range(5)], refresh=[], expire=[],
                               expires_at=LATER, now=NOW)
        p1 = suggestions.list_page(s, line_id=line, limit=2)
        p2 = suggestions.list_page(s, line_id=line, limit=2, cursor=p1.next_cursor)
        p3 = suggestions.list_page(s, line_id=line, limit=2, cursor=p2.next_cursor)
        got = p1.items + p2.items + p3.items
        assert sorted(x.dedupe_key for x in got) == [f"repeat_stop:p:{i}" for i in range(5)]
        assert [x.id for x in got] == sorted((x.id for x in got), reverse=True) and p3.next_cursor is None


def test_bad_inputs_are_clean_errors(a, line):
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            suggestions.apply_sync(s, line, create=[card("k", kind="nope")], refresh=[], expire=[],
                                   expires_at=LATER, now=NOW)
        with pytest.raises(StoreInvalidInput):
            suggestions.list_page(s, status="maybe")
        with pytest.raises(StoreNotFound):
            suggestions.accept(s, uuid.uuid4())


def test_rls_other_tenant_sees_nothing_and_cannot_decide(a, b, line, engine):
    with a() as s:
        suggestions.apply_sync(s, line, create=[card("rls:1")], refresh=[], expire=[], expires_at=LATER, now=NOW)
        sid = suggestions.list_page(s, line_id=line).items[0].id
    with b() as s:
        assert all(x.id != sid for x in suggestions.list_page(s).items)
        with pytest.raises(StoreNotFound):
            suggestions.get(s, sid)
        with pytest.raises(StoreNotFound):
            suggestions.accept(s, sid)
        with pytest.raises(StoreNotFound):
            suggestions.apply_sync(s, line, create=[card("rls:2")], refresh=[], expire=[], expires_at=LATER, now=NOW)
    with engine.connect() as conn:
        rls = conn.execute(text("select relrowsecurity from pg_class where relname = 'suggestion'")).scalar_one()
    assert rls is True
