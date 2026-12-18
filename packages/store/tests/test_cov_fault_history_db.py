"""Coverage for store.fault_history: prefill, record/skip a fix, candidates, occurrences, stats (422/409/404, cross-tenant)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import fault_history as fh
from store import lines, machines, plants, tickets
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def _tag():
    return uuid.uuid4().hex[:6]


@pytest.fixture
def env(a, tenants):
    me = (tenants[0].user_id, "Admin")
    with a() as s:
        p = plants.create(s, f"FH {_tag()}")
        ln = lines.create(s, p.id, "L1")
        m = machines.create(s, ln.id, "Press")
    return p, ln, m, me


def fault_ticket(s, p, ln, m, me, *, code="E-12", close=True, **kw):
    t = tickets.create(s, p.id, title=f"Fault {_tag()}", by=me, owner=me, line_id=ln.id, machine_id=m.id, fault_code=code,
                       stop_minutes=12, cause="worn belt", **kw)
    tickets.update_fields(s, t["id"], me, parts_note="2x belt; fuse\nbelt")
    if close:
        tickets.add_comment(s, t["id"], me, "replaced the belt")
        tickets.set_status(s, t["id"], me, "done")
    return t


def test_clean_and_split_parts():
    assert fh.clean_parts([" Fan  1 ", "fan 1", "", "x" * 200]) == ["Fan 1", "x" * fh.MAX_PART]
    assert len(fh.clean_parts([str(i) for i in range(30)])) == fh.MAX_PARTS
    assert fh.split_parts("2x fan; fuse\ncontactor, Fuse") == ["2x fan", "fuse", "contactor"]
    assert fh.split_parts("") == []


def test_prefill_record_skip(a, b, env):
    p, ln, m, me = env
    with a() as s:
        t = fault_ticket(s, p, ln, m, me)
        pre = fh.prefill(s, t["id"])
        assert pre["answered"] is None and pre["cause"] == "worn belt" and pre["fix_text"] == "replaced the belt"
        assert pre["parts"] == ["2x belt", "fuse", "belt"]
        assert pre["minutes"] == 12
        sk = fh.skip_fix(s, t["id"], me)
        assert sk["skipped"] is True and fh.prefill(s, t["id"])["answered"] == "skipped"
        rec = fh.record_fix(s, t["id"], me, cause=" belt ", fix_text="new belt", parts=["Belt", "belt"], minutes=30)
        assert rec["skipped"] is False and rec["parts"] == ["Belt"] and rec["minutes"] == 30
        assert fh.prefill(s, t["id"])["answered"] == "fixed"
        again = fh.skip_fix(s, t["id"], me)                     # a later skip never wipes an answer
        assert again["skipped"] is False and again["cause"] == "belt"
        for kw in ({"cause": "", "fix_text": " "}, {"cause": "x" * (fh.MAX_CAUSE + 1), "fix_text": ""},
                   {"cause": "c", "fix_text": "f" * (fh.MAX_FIX + 1)}, {"cause": "c", "fix_text": "", "minutes": -1},
                   {"cause": "c", "fix_text": "", "minutes": 100001}):
            with pytest.raises(StoreInvalidInput) as e:
                fh.record_fix(s, t["id"], me, **kw)
            assert e.value.details["ticket_code"] in (fh.EMPTY, fh.TOO_LONG, fh.MINUTES_INVALID)
        open_t = fault_ticket(s, p, ln, m, me, close=False)
        for call in (lambda: fh.record_fix(s, open_t["id"], me, cause="c", fix_text="f"), lambda: fh.skip_fix(s, open_t["id"], me)):
            with pytest.raises(StoreInvalidTransition) as e:
                call()
            assert e.value.details["ticket_code"] == fh.NOT_CLOSED
        wont = fault_ticket(s, p, ln, m, me, close=False)
        tickets.set_status(s, wont["id"], me, "done", close_reason="wont_fix")
        with pytest.raises(StoreInvalidTransition):
            fh.record_fix(s, wont["id"], me, cause="c", fix_text="f")
        with pytest.raises(StoreNotFound):
            fh.prefill(s, uuid.uuid4())
        with pytest.raises(StoreNotFound):
            fh.record_fix(s, uuid.uuid4(), me, cause="c", fix_text="f")
    with b() as s:
        with pytest.raises(StoreNotFound):
            fh.prefill(s, t["id"])
        with pytest.raises(StoreNotFound):
            fh.record_fix(s, t["id"], me, cause="c", fix_text="f")
        assert fh.candidates(s, fault_code="E-12", alarm_text=None) == []


def test_subjects_candidates_occurrences_stats(a, b, env):
    p, ln, m, me = env
    code = f"Z-{_tag()}".upper()
    with a() as s:
        t = fault_ticket(s, p, ln, m, me, code=code)
        fh.record_fix(s, t["id"], me, cause="belt", fix_text="swapped", parts=["belt"])
        alarm = fault_ticket(s, p, ln, m, me, code=None)
        tickets.add_link(s, alarm["id"], me, kind="related", target="alarm", ref="a1", label="Alarm 77 overtemp")
        subj = fh.subject_for_ticket(s, t["id"])
        assert subj["fault_code"] == code and subj["machine_id"] == m.id
        ms = fh.subject_for_machine(s, m.id)
        assert ms["machine_id"] == m.id and ms["ticket_id"] is not None
        empty_m = machines.create(s, ln.id, "Idle")
        assert fh.subject_for_machine(s, empty_m.id)["ticket_id"] is None
        with pytest.raises(StoreNotFound):
            fh.subject_for_machine(s, uuid.uuid4())
        with pytest.raises(StoreNotFound):
            fh.subject_for_ticket(s, uuid.uuid4())
        got = fh.candidates(s, fault_code=code.lower().replace("-", " "), alarm_text="  ")
        assert [c["fix_text"] for c in got] == ["swapped"]
        assert fh.candidates(s, fault_code=None, alarm_text="x") == []
        assert fh.candidates(s, fault_code="€", alarm_text=None) == []
        since = datetime.now(timezone.utc) - timedelta(days=1)
        occ = fh.occurrences(s, line_id=ln.id, since=since)
        assert {o["id"] for o in occ} >= {t["id"], alarm["id"]}
        assert next(o for o in occ if o["id"] == t["id"])["fixed_at"] is not None
        assert fh.occurrences(s, plant_id=p.id, since=since)
        assert fh.occurrences(s, plant_id=p.id, since=datetime.now(timezone.utc) + timedelta(days=1)) == []
        assert fh.machine_names(s, []) == {} and fh.machine_names(s, [m.id]) == {m.id: "Press"}
        st = fh.stats(s, p.id, days=9999)
        assert st["closed"] >= 2 and st["written"] == 1 and st["not_asked"] == st["closed"] - 1 - st["skipped"]
        assert fh.stats(s, p.id, days=0, now=datetime.now(timezone.utc) + timedelta(days=5))["closed"] == 0
    with b() as s:
        assert fh.candidates(s, fault_code=code, alarm_text="x") == []
        assert fh.occurrences(s, plant_id=p.id, since=since) == []
        assert fh.machine_names(s, [m.id]) == {}
        assert fh.stats(s, p.id)["closed"] == 0
        with pytest.raises(StoreNotFound):
            fh.subject_for_machine(s, m.id)
