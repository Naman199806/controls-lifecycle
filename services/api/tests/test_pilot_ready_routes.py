"""Pilot-ready routes (brief 243): checklist, baseline lock, dashboard, read-only proof, templates, and the saved-mapping
reuse and column-change warning with a starter template. In-memory source; no database, network or LLM."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from parser.tables import read_tables

from api.routes import pilot_ready as routes
from api.routes.table_import import build_preview
from rules import pilot_ready as pr
from rules.table_mapping import header_signature
from v3_harness import make_client, principal

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
LINE = uuid4()
READER = principal(scopes=frozenset({"plant:read"}))
WRITER = principal(scopes=frozenset({"plant:read", "plant:write"}))
FIX = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "pilot_ready"


def facts(**over) -> routes.PilotReadyFacts:
    base = dict(line="Line 3", plant="Plant North", stop_count=100, first_stop=date(2026, 11, 1), last_stop=date(2026, 11, 14),
                stops_with_reason=90, owners=["Dana Ruiz"], kpis_trusted=4, kpis_total=4, shift_count=3,
                baseline_locked_on=None, first_data=date(2026, 11, 1), first_win=None, first_win_at=None)
    return routes.PilotReadyFacts(**{**base, **over})


class FakeSource:
    def __init__(self) -> None:
        self.f: dict[UUID, routes.PilotReadyFacts] = {LINE: facts()}
        self.locked: list[UUID] = []
        self.conns: list[routes.ReadOnlyProofConnection] = []

    def facts(self, s, tenant_id, line_id, now):
        f = self.f.get(line_id)
        if f is not None and line_id in self.locked:
            return f.model_copy(update={"baseline_locked_on": now.date()})
        return f

    def lines(self, s, tenant_id, after, limit):
        ids = sorted(self.f, key=str)
        return [i for i in ids if after is None or str(i) > str(after)][:limit]

    def lock_baseline(self, s, tenant_id, line_id, user_id, now):
        if line_id in self.locked or self.f[line_id].stop_count == 0:
            return False
        self.locked.append(line_id)
        return True

    def unlock_baseline(self, s, tenant_id, line_id):
        self.locked.remove(line_id)

    def proof(self, s, tenant_id):
        return self.conns


@pytest.fixture
def env(monkeypatch):
    src = FakeSource()

    @contextmanager
    def session(*a, **k):
        yield object()

    monkeypatch.setattr(routes, "_source", lambda: src)
    monkeypatch.setattr(routes, "tenant_db", session)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_now] = lambda: NOW
    who.current = READER
    return c, who, src


def test_checklist_one_line(env):
    c, _, _ = env
    r = c.get(f"/lines/{LINE}/pilot-ready")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["passed"] == 5 and b["total"] == 6 and not b["ready"] and b["status"] == "in_progress"
    assert b["days_since_first_data"] == 30
    by = {i["key"]: i for i in b["items"]}
    assert by["baseline"]["passed"] is False and by["baseline"]["fix"].startswith("Lock the baseline")
    assert by["stop_days"]["number"] == "14 days of stops" and by["reason_coverage"]["number"] == "90% of 100 stops have a reason"


def test_unknown_line_is_404(env):
    c, _, _ = env
    assert c.get(f"/lines/{uuid4()}/pilot-ready").status_code == 404


def test_locking_the_baseline_makes_the_line_ready_and_needs_write(env):
    c, who, src = env
    assert c.post(f"/lines/{LINE}/pilot-ready/baseline-lock").status_code == 403
    who.current = WRITER
    r = c.post(f"/lines/{LINE}/pilot-ready/baseline-lock")
    assert r.status_code == 201 and r.json()["ready"] and r.json()["status"] == "ready"
    assert c.post(f"/lines/{LINE}/pilot-ready/baseline-lock").status_code == 409           # already locked
    assert c.delete(f"/lines/{LINE}/pilot-ready/baseline-lock").json()["ready"] is False


def test_nothing_to_lock_without_stops(env):
    c, who, src = env
    src.f[LINE] = facts(stop_count=0, first_stop=None, last_stop=None, stops_with_reason=0, first_data=None)
    who.current = WRITER
    assert c.post(f"/lines/{LINE}/pilot-ready/baseline-lock").status_code == 409
    b = c.get(f"/lines/{LINE}/pilot-ready").json()
    assert b["status"] == "no_data" and not b["ready"]
    assert b["days_since_first_data"] is None


def test_dashboard_lists_lines_with_status_and_first_win(env):
    c, _, src = env
    other = uuid4()
    src.f[other] = facts(line="Line 4", first_stop=None, last_stop=None, stop_count=0, stops_with_reason=0, first_data=None)
    src.f[LINE] = facts(first_win="Fixed the repeat Filler jam", first_win_at=datetime(2026, 11, 20, tzinfo=timezone.utc))
    src.locked.append(LINE)
    b = c.get("/pilot-ready/dashboard").json()
    rows = {x["line"]: x for x in b["lines"]}
    assert rows["Line 3"]["status"] == "ready" and rows["Line 3"]["first_win"] == "Fixed the repeat Filler jam"
    assert rows["Line 3"]["days_since_first_data"] == 30 and b["ready"] == 1
    assert rows["Line 4"]["status"] == "no_data" and "At least 14 days of stops" in rows["Line 4"]["failing"]
    p1 = c.get("/pilot-ready/dashboard?limit=1").json()
    assert len(p1["lines"]) == 1 and p1["next_cursor"]
    p2 = c.get(f"/pilot-ready/dashboard?limit=1&after={p1['next_cursor']}").json()
    assert len(p2["lines"]) == 1 and p2["next_cursor"] is None and p2["lines"][0]["line_id"] != p1["lines"][0]["line_id"]


def test_read_only_proof_lists_every_connection_as_read(env):
    c, _, src = env
    src.conns = [routes.ReadOnlyProofConnection(connection_id="c1", plant="Plant North", line="Line 3", kind="opcua",
                                        endpoint="opc.tcp://10.0.0.5:4840", status="on", signals_read=2, reads_truncated=False,
                                        reads=[routes.ReadOnlyProofRead(address="ns=2;s=Filler.Run", role="run_state", machine="Filler 1"),
                                               routes.ReadOnlyProofRead(address="ns=2;s=Filler.Good", role="good_count", machine=None)])]
    b = c.get("/pilot-ready/read-only-proof").json()
    assert b["connections"][0]["direction"] == "read" and "never writes" in b["statement"]
    t = c.get("/pilot-ready/read-only-proof/text")
    assert t.status_code == 200 and t.headers["content-type"].startswith("text/plain")
    assert "Direction: read (read only)" in t.text and "ns=2;s=Filler.Run  as run state of Filler 1" in t.text
    src.conns = []
    assert "No connection is set up yet." in c.get("/pilot-ready/read-only-proof/text").text


def test_templates_endpoint_lists_all_eight(env):
    c, _, _ = env
    ts = c.get("/pilot-ready/templates").json()["templates"]
    assert [t["key"] for t in ts] == ["maintainx", "fiix", "upkeep", "limble", "sap_pm", "mes_csv", "mes_excel", "sql_view"]
    assert ts[0]["mapping"]["Asset"] == "machine" and ts[5]["target"] == "stops"


# ---- saved mapping reuse and the column-change warning, with a template's file -------------------------------------

MACHINES = [("m1", "Filler 1"), ("m2", "Capper 2"), ("m3", "Labeler 3"), ("m4", "Case Packer 4")]


def _preview(f, **kw):
    base = dict(sheet=None, line_id=uuid.UUID(int=3), line="Line 3", machines=MACHINES, aliases={}, source_name="MES downtime report",
                target=None, locale="en-US", saved=None, person=None, llm=None, use_ai=False, ideal_cycle_seconds=None, duration_units={})
    return build_preview(f=f, **{**base, **kw})


def test_a_template_as_the_mapping_asks_nothing_then_the_saved_one_is_reused_and_a_changed_column_warns():
    t = pr.BY_KEY["mes_csv"]
    raw = (FIX / t.sample).read_text()
    f = read_tables(raw.encode(), t.sample)
    table = f.sheet(None)
    first, _ = _preview(f, target=t.target, person=pr.mapping_for(t, table.headers))
    assert first.ready and first.summary.imported == 4 and {c.origin for c in first.columns} == {"person"}

    class Saved:
        id = uuid4()
        source_name = t.source_name
        target = t.target
        options: dict = {}
        confirmed_at = datetime(2026, 11, 7, tzinfo=timezone.utc)
        headers = table.headers
        mapping = {c.header: c.field or "notes" for c in first.columns}
        signature = header_signature(table.headers)

    again, usage = _preview(f, saved=Saved)
    assert again.saved.status == "reused" and again.no_questions and usage is None
    changed = read_tables(raw.replace("Planned", "Is Planned").encode(), t.sample)
    asked, _ = _preview(changed, saved=Saved)
    assert asked.saved.status == "changed" and not asked.no_questions
    assert (asked.saved.added_headers, asked.saved.removed_headers) == (["Is Planned"], ["Planned"])
    assert pr.match_template(changed.sheet(None).headers) is None        # a changed template header: not matched blindly
