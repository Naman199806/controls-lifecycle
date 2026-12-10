"""Job notes routes (brief 155). Mapping and validation run without a database; the flow runs on a real Postgres
(all migrations, RLS) and skips without STORE_TEST_DATABASE_URL. FakeLLM only, no network.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from sqlalchemy import text

from api.routes import job_notes as routes

REPO = Path(__file__).resolve().parents[3]
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
AI = frozenset({"plant:read", "plant:write", "ai:use"})
NOW = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)


# ---- without a database -----------------------------------------------------------------------------

def _inputs(**kw):
    mid, lid = uuid.uuid4(), uuid.uuid4()
    stop = N(kind="incident", id=uuid.uuid4(), title="Infeed jam", machine_id=mid, machine_name="Filler 1",
             line_id=lid, fault_code="F-231", started_at=NOW, status="open", is_open=True)
    lib = uuid.uuid4()
    p = N(kind="incident", id=uuid.uuid4(), title="Infeed jam", machine_id=mid, fault_code="f231",
          started_at=NOW - timedelta(days=3), status="resolved", fix_text="Replaced the photo-eye",
          parts=(N(catalog="42EF-D2MPAK-F4", qty=1, event_id=uuid.uuid4()),), confirmed_summary="Eye dirty: cleaned.",
          summary_library_item_id=lib)
    d = dict(stop=stop, past=[p], meanings=[], bins={"42EF-D2MPAK-F4": N(id=uuid.uuid4(), bin="A-03-2", on_hand=2)},
             loto=N(id=uuid.uuid4(), energy_sources=2, kinds=("electrical",)))
    d.update(kw)
    return N(**d), lid, lib


def test_to_ai_inputs_maps_store_facts_to_cited_records_with_app_links():
    inp, lid, lib = _inputs()
    stop, recs = routes.to_ai_inputs(inp)
    assert stop.ref == f"incident:{inp.stop.id}"
    by = {}
    for r in recs:
        by.setdefault(r.slot, r)                       # the first record of each slot
    assert by["fixes"].href == f"/lines/{lid}/hub/{lib}" and by["fixes"].facts["confirmed"]
    assert by["part"].href.startswith(f"/incidents/{inp.past[0].id}#event-")
    assert by["safety"].href == f"/lines/{lid}/loto?machine={inp.stop.machine_id}"
    assert any(r.ref.startswith("storeroom_item:") and r.href == "/spares?q=42EF-D2MPAK-F4" for r in recs)
    assert routes.back_up_time(inp) is None            # brief 152 not wired yet


def test_ai_is_used_only_with_the_ai_scope():
    fake = object()
    assert routes._llm_for(N(scopes=AI), fake) is fake and routes._llm_for(N(scopes=WRITE), fake) is None


def test_summary_out_labels_and_never_says_filed_for_a_draft():
    base = dict(id=uuid.uuid4(), incident_id=uuid.uuid4(), line_id=uuid.uuid4(), language="en",
                draft_text="Eye dirty.", body={"sentences": [{"text": "Eye dirty.", "cites": ["e1"]}]}, edited=False,
                confirmed_by_name=None, confirmed_at=None, library_item_id=None, created_at=NOW, text=None)
    d = routes.summary_out(N(status="draft", origin="ai", **base))
    assert not d.filed and d.line_main_href is None and "needs a person to confirm" in d.label
    assert d.sentences[0].cites == ["e1"]
    c = routes.summary_out(N(**{**base, "status": "confirmed", "origin": "rules", "confirmed_by_name": "Ana",
                                "edited": True, "text": "Eye dirty: cleaned.", "library_item_id": uuid.uuid4()}))
    assert c.filed and c.label == "Confirmed by Ana (edited)" and c.line_main_href.startswith("/lines/")


def test_validation():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    sid = uuid.uuid4()
    assert c.post(f"/job-summaries/{sid}/confirm", json={"your_name": ""}).status_code == 422
    assert c.post(f"/job-summaries/{sid}/confirm", json={"your_name": "A", "text": ""}).status_code == 422
    assert c.get(f"/incidents/{sid}/job-brief", params={"language": "x" * 17}).status_code == 422


# ---- on a real database ------------------------------------------------------------------------------

def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.job_summary')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0071 existed
                files = [REPO / "db" / "migrations" / "0071_job_notes.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    out: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        ta = conn.execute(text("insert into tenant (name) values ('Job notes A') returning id")).scalar_one()
        tb = conn.execute(text("insert into tenant (name) values ('Job notes B') returning id")).scalar_one()
        for name, t in (("tech", ta), ("other", tb)):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": t, "u": uid})
            out[name] = (str(t), str(uid))
    return out


@pytest.fixture
def client(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    llm = {"current": None}
    c.app.dependency_overrides[routes.get_job_notes_llm] = lambda: llm["current"]

    def as_(name: str, scopes=AI):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=scopes)
        return c
    return as_, llm


def _seed(engine, tenant, user):
    from store import audit, incidents as inc, lines, machines, plants, tenant_session
    with tenant_session(engine, tenant, user) as s:
        ln = lines.create(s, plants.create(s, f"JN plant {uuid.uuid4().hex[:6]}").id, "Filler line 1")
        m = machines.create(s, ln.id, "Filler 1")
        p = inc.create(s, inc.IncidentIn(title="Infeed jam", machine_id=m.id, fault_code="F-231",
                                         started_at=datetime.now(timezone.utc) - timedelta(days=4)))
        inc.add_event(s, p.id, inc.EventIn(kind="part_used", data={"catalog": "42EF-D2MPAK-F4", "qty": 1}))
        inc.set_status(s, p.id, "resolved", fix_text="Replaced the infeed photo-eye")
        s.conn.execute(text("insert into storeroom_item (tenant_id, raw_part_number, quantity, bin) values "
                            "(:t, '42EF-D2MPAK-F4', 3, 'B-01-4')"), {"t": s.tenant_id})
        audit.put_template(s, m.id, [audit.EnergySourceIn("electrical", "Main disconnect", "Q1", "")])
        now_ = inc.create(s, inc.IncidentIn(title="Infeed jam again", machine_id=m.id, fault_code="F231"))
    return str(ln.id), str(m.id), str(p.id), str(now_.id)


def test_brief_then_summary_confirm_files_to_line_main(engine, client, people):
    as_, llm = client
    ln, m, past_id, stop_id = _seed(engine, *people["tech"])

    # brief without AI scope: templates, every cite among the records
    r = as_("tech", WRITE).get(f"/incidents/{stop_id}/job-brief")
    assert r.status_code == 200, r.text
    b = r.json()
    assert [x["slot"] for x in b["lines"]] == ["meaning", "fixes", "part", "safety"] and len(b["lines"]) <= 5
    refs = {x["ref"] for x in b["records"]}
    assert all(set(x["cites"]) <= refs and x["cites"] for x in b["lines"])
    assert "B-01-4" in b["lines"][2]["text"] and b["ai_status"] == "not_configured"

    # with AI: one line cites a record it was not given -> template instead
    llm["current"] = FakeLLM([LLMResponse(text=json.dumps({"lines": [
        {"slot": "fixes", "text": "Swapping the infeed photo-eye fixed it.", "cites": ["R9"]},
        {"slot": "meaning", "text": "Last time it was an infeed jam.", "cites": ["R1"]}]}),
        model="fake-1", usage=Usage(10, 10))])
    b = as_("tech").get(f"/incidents/{stop_id}/job-brief", params={"language": "es"}).json()
    assert b["language"] == "es" and {x["slot"]: x["origin"] for x in b["lines"]}["fixes"] == "rules"
    assert {x["slot"]: x["origin"] for x in b["lines"]}["meaning"] == "ai"
    safety = b["lines"][-1]
    assert safety["slot_label"] == "Seguridad" and safety["source_text"] and "lock out" in safety["source_text"]

    # summary: refused while open, drafted after resolve, not in line main until confirmed
    assert as_("tech").post(f"/incidents/{stop_id}/job-summary/draft", json={}).status_code == 409
    from store import incidents as inc, line_hub, tenant_session
    with tenant_session(engine, *people["tech"]) as s:
        inc.add_event(s, uuid.UUID(stop_id), inc.EventIn(kind="action", text="Cleaned the reflector", result="worked"))
        inc.set_status(s, uuid.UUID(stop_id), "resolved", fix_text="Cleaned the reflector")
    llm["current"] = None
    d = as_("tech").post(f"/incidents/{stop_id}/job-summary/draft", json={"language": "en"}).json()
    assert d["ai_status"] == "not_configured" and d["summary"]["status"] == "draft"
    assert 2 <= len(d["summary"]["sentences"]) <= 4 and not d["summary"]["filed"]
    with tenant_session(engine, *people["tech"]) as s:
        assert not any("reflector" in (x.body or "").lower() for x in line_hub.line_main(s, uuid.UUID(ln)).items)
    view = as_("tech", READ).get(f"/incidents/{stop_id}/job-summary").json()
    assert view["stop_closed"] and view["summary"]["id"] == d["summary"]["id"]

    sid = d["summary"]["id"]
    assert as_("other").post(f"/job-summaries/{sid}/confirm", json={"your_name": "Eve"}).status_code == 404
    c = as_("tech").post(f"/job-summaries/{sid}/confirm",
                         json={"your_name": "Ana", "text": "Reflector dusty: cleaned it, running."}).json()
    assert c["status"] == "confirmed" and c["filed"] and c["edited"] and c["line_main_href"].startswith(f"/lines/{ln}/hub/")
    assert as_("tech").post(f"/job-summaries/{sid}/confirm", json={"your_name": "Ana"}).status_code == 409
    with tenant_session(engine, *people["tech"]) as s:
        assert any("Reflector dusty" in (x.body or "") for x in line_hub.line_main(s, uuid.UUID(ln)).items)

    # a later stop's brief now cites the confirmed summary in line main
    with tenant_session(engine, *people["tech"]) as s:
        nxt = inc.create(s, inc.IncidentIn(title="Infeed jam 3", machine_id=uuid.UUID(m), fault_code="F-231"))
    b = as_("tech", WRITE).get(f"/incidents/{nxt.id}/job-brief").json()
    fixes = next(x for x in b["lines"] if x["slot"] == "fixes")
    assert "Reflector dusty" in fixes["text"]
    assert any(x["href"] == c["line_main_href"] for x in b["records"] if x["ref"] in fixes["cites"])


def test_work_order_brief_and_tenant_isolation(engine, client, people):
    as_, _ = client
    t, u = people["tech"]
    from store import lines, machines, plants, tenant_session
    with tenant_session(engine, t, u) as s:
        ln = lines.create(s, plants.create(s, "WO plant").id, "Line 2")
        mm = machines.create(s, ln.id, "Capper 2")
        s.conn.execute(text("insert into work_order (tenant_id, machine_id, description, failure_code, opened_at, "
                            "closed_at, wo_type) values (:t, :m, 'Replaced capper chuck', 'E-21', :o, :o, 'corrective')"),
                       {"t": t, "m": mm.id, "o": datetime.now(timezone.utc) - timedelta(days=10)})
        wo = s.conn.execute(text("insert into work_order (tenant_id, machine_id, description, failure_code, opened_at, "
                                 "wo_type) values (:t, :m, 'Capper stop', 'E21', :o, 'corrective') returning id"),
                            {"t": t, "m": mm.id, "o": datetime.now(timezone.utc)}).scalar_one()
    b = as_("tech", READ).get(f"/work-orders/{wo}/job-brief").json()
    assert b["stop_kind"] == "work_order" and b["is_open"]
    assert "Replaced capper chuck" in next(x for x in b["lines"] if x["slot"] == "fixes")["text"]
    assert as_("other", READ).get(f"/work-orders/{wo}/job-brief").status_code == 404
