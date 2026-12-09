"""Failure-code map and machine aliases (brief 118) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import lines, machines, plants
from store import failure_codes as fc
from store.errors import StoreInvalidInput, StoreNotFound


def a_line(s, *names):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Alias plant {tag}")
    ln = lines.create(s, p.id, f"Line 2 {tag}")
    return ln, [machines.create(s, ln.id, n) for n in names]


# ---- failure-code map -----------------------------------------------------------------------------------

def test_suggest_then_a_person_confirms(a):
    with a() as s:
        tag = "z" + uuid.uuid4().hex[:8]
        pat = f"comms hmi loss {tag}"
        e = fc.suggest(s, "Comms LOSS hmi " + tag, "comms-loss-hmi", label="comms loss hmi",
                       occurrences=3, evidence_ids=["work_order:r9", "work_order:r10"])
        assert (e.pattern, e.code, e.source, e.confirmed) == (pat, "COMMS-LOSS-HMI", "suggested", False)
        assert e.evidence_ids == ["work_order:r9", "work_order:r10"] and e.created_by is not None
        assert pat not in dict(fc.confirmed_map(s))            # a suggestion never applies by itself
        again = fc.suggest(s, pat, "COMMS-LOSS", occurrences=4)          # refreshed, still one row
        assert (again.id, again.code, again.occurrences) == (e.id, "COMMS-LOSS", 4)
        ok = fc.confirm(s, e.id, code="HMI COMMS")
        assert (ok.source, ok.code, ok.confirmed_by is not None, ok.confirmed_at is not None) == (
            "confirmed", "HMI-COMMS", True, True)
        assert dict(fc.confirmed_map(s))[pat] == "HMI-COMMS"
        # a later suggestion for a confirmed pattern changes nothing
        assert fc.suggest(s, pat, "OTHER", occurrences=9) == ok


def test_add_confirmed_list_and_delete(a):
    with a() as s:
        tag = uuid.uuid4().hex[:6]
        e = fc.add_confirmed(s, f"film break {tag}", "FILM-BREAK")
        assert e.confirmed and e.pattern == " ".join(sorted(["film", "break", tag]))
        conf = [x.id for x in fc.list_codes(s, source="confirmed", limit=200).items]
        assert e.id in conf
        with pytest.raises(StoreInvalidInput):
            fc.list_codes(s, source="maybe")
        fc.delete_code(s, e.id)
        with pytest.raises(StoreNotFound):
            fc.get_code(s, e.id)


@pytest.mark.parametrize("kw", [
    {"pattern": "   "}, {"pattern": " ".join(f"w{i}" for i in range(13))}, {"pattern": 7},
    {"code": ""}, {"code": "-LEADING"}, {"code": "X" * 41}, {"code": "BAD!"},
    {"evidence_ids": ["x"] * 201}, {"occurrences": -1}, {"label": " "},
])
def test_bad_inputs(a, kw):
    base = {"pattern": "comms loss", "code": "COMMS"}
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            fc.suggest(s, **{**base, **kw})


def test_map_is_tenant_isolated(a, b):
    with a() as s:
        e = fc.add_confirmed(s, f"secret fault {uuid.uuid4().hex[:6]}", "SECRET")
    with b() as s:
        assert e.pattern not in dict(fc.confirmed_map(s))
        with pytest.raises(StoreNotFound):
            fc.get_code(s, e.id)
        with pytest.raises(StoreNotFound):
            fc.confirm(s, e.id)
        assert e.id not in [x.id for x in fc.list_codes(s, limit=200).items]
        # RLS refuses a row written for another tenant
        with pytest.raises(Exception):
            s.conn.execute(text("insert into failure_code_map (id, tenant_id, pattern, code) values "
                                "(gen_random_uuid(), (select tenant_id from failure_code_map limit 1), 'x', 'X')"))


# ---- machine aliases ------------------------------------------------------------------------------------

def test_alias_saved_normalised_and_reused(a):
    with a() as s:
        ln, (r4, c2) = a_line(s, "Robot 4", "Conveyor 2")
        al = fc.save_alias(s, ln.id, c2.id, "  Conv 2 infeed ")
        assert (al.raw_name, al.normalised, al.machine, al.confirmed_by is not None) == (
            "Conv 2 infeed", "conveyor 2 infeed", "Conveyor 2", True)
        assert fc.aliases_for_line(s, ln.id) == {"conveyor 2 infeed": str(c2.id)}
        # another spelling of the same name updates the one alias
        al2 = fc.save_alias(s, ln.id, r4.id, "CONV-02 INFEED")
        assert al2.id == al.id and al2.machine_id == r4.id
        assert [x.id for x in fc.list_aliases(s, ln.id).items] == [al.id]
        fc.delete_alias(s, al.id)
        assert fc.aliases_for_line(s, ln.id) == {}


def test_alias_checks_machine_line_and_name(a):
    with a() as s:
        ln, (r4,) = a_line(s, "Robot 4")
        other, (x,) = a_line(s, "Robot 9")
        with pytest.raises(StoreInvalidInput):
            fc.save_alias(s, ln.id, x.id, "Rbt 9")                 # not on this line
        with pytest.raises(StoreNotFound):
            fc.save_alias(s, ln.id, uuid.uuid4(), "Rbt 4")
        with pytest.raises(StoreNotFound):
            fc.save_alias(s, uuid.uuid4(), r4.id, "Rbt 4")
        for bad in ("", "  ", "---", "x" * 201):
            with pytest.raises(StoreInvalidInput):
                fc.save_alias(s, ln.id, r4.id, bad)


def test_aliases_are_tenant_isolated(a, b):
    with a() as s:
        ln, (r4,) = a_line(s, "Robot 4")
        al = fc.save_alias(s, ln.id, r4.id, "Rbt 4 cell")
    with b() as s:
        assert fc.aliases_for_line(s, ln.id) == {}
        with pytest.raises(StoreNotFound):
            fc.get_alias(s, al.id)
        with pytest.raises(StoreNotFound):
            fc.list_aliases(s, ln.id)
        with pytest.raises(StoreNotFound):
            fc.save_alias(s, ln.id, r4.id, "steal")
        with pytest.raises(StoreNotFound):
            fc.delete_alias(s, al.id)
