"""Brief 226: the reader over the org, goal and KPI names, with stand-in modules (no database)."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from store import manager_views as mv

S = NS(user_id="me", tenant_id="t")


class Chart:
    """Shaped like brief 223's ``Org(s)``: loaded once, no session argument, ``slices`` for dotted lines."""

    def __init__(self, s):
        self.positions = [NS(person_id="me"), NS(person_id="wei"), NS(person_id=None)]
        self.people = {"wei": NS(name="Wei Chen")}
        self.departments = [NS(id="d1")]

    def subtree(self, user_id, direct_only=False):
        return ["a"]

    def sees_all(self, viewer):
        return viewer == "boss"

    def slices(self, viewer, person):
        return [("line", "L1")] if (viewer, person) == ("me", "wei") else []


def reader(**kw):
    kw.setdefault("org", NS(Org=Chart))
    return mv.Readers(S, kpi_def=lambda k: None, result_facts=lambda *a: (None, None, None), **kw)


def test_uses_the_loaded_chart_and_derives_dotted_lines_from_slices(monkeypatch):
    monkeypatch.setattr(mv, "_module", lambda name: None)
    r = reader()
    assert r.subtree("me") == ["a"] and r.departments()[0].id == "d1" and r.name_of("wei") == "Wei Chen"
    assert [(u, d.target_kind, d.target_id) for u, d in r.dotted_into("me")] == [("wei", "line", "L1")]
    assert r.is_company_viewer("boss") and not r.is_company_viewer("me")
    assert r.goals_for("me") == [] and r.kpis_for("me") == [] and r.checkins("g") == []       # not installed yet


def test_passes_the_session_and_the_chart_where_the_store_wants_them(monkeypatch):
    monkeypatch.setattr(mv, "_module", lambda name: None)
    seen = []

    def kpis_for(s, user_id, org=None):
        seen.append((s, user_id, type(org)))
        return []

    reader(kpis=NS(kpis_for=kpis_for), goals=NS(goals_for=lambda s, u: [s.user_id])).kpis_for("x")
    assert seen == [(S, "x", Chart)]
    assert reader(goals=NS(goals_for=lambda s, u: [s.user_id])).goals_for("x") == ["me"]


def test_no_org_chart_is_not_ready(monkeypatch):
    monkeypatch.setattr(mv, "_module", lambda name: None)
    with pytest.raises(mv.NotReady):
        reader(org=None)
