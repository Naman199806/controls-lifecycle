"""E2E (brief 155): every stop, solved once. A brief before the job, a confirmed summary after it, found next time.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise); scripted FakeLLM, no network.
Synthetic data only. The router is mounted on a local app (api.main is lead-owned; see the PR's integration notes).

1. Last month Raj fixed fault F-231 on Filler 1 by swapping the infeed photo-eye (42EF-D2MPAK-F4, a part used event);
   the storeroom has two in bin A-03-2 and the filler has a LOTO procedure.
2. At 02:00 the filler stops again with F-231. The tech opens the stop and reads the job brief: what it meant last
   time, the fix that worked, the part and its bin, the LOTO safety line. The model also tries to cite a record it
   was not given: that line is dropped and the fixed template writes it instead. Every line cites a given record.
3. The tech logs a try and resolves the stop. The summary is drafted from the fix log (2 to 4 cited sentences); it is
   a draft, so line main does not have it.
4. The tech confirms with one small edit. Only now it is filed to line main under Filler 1 · F-231, approver named.
5. Next week Lucía, who reads Spanish, gets the brief for the next F-231 stop: it cites the confirmed summary in line
   main, part numbers untouched, and the safety line in Spanish with its English source.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.job_summary')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0071 existed
                files = [MIGRATIONS / "0071_job_notes.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


class Scripted:
    """No network: answers the brief by citing the ids it was shown (plus one it was not), and the summary
    with cited sentences."""

    def __init__(self):
        self.calls: list[dict] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        prompt = messages[0].text
        self.calls.append({"system": system, "prompt": prompt})
        ids = {line.split("]")[0][1:]: line for line in prompt.splitlines() if line.startswith("[")}
        if '"lines"' in system:
            meaning = next(k for k, v in ids.items() if "slot=meaning" in v)
            part = [k for k, v in ids.items() if "slot=part" in v]
            es = "Spanish" in system
            lines = [
                {"slot": "meaning", "text": "La última vez fue un atasco en la entrada." if es else
                 "Last time this was an infeed jam.", "cites": [meaning]},
                {"slot": "fixes", "text": "Swap the photo-eye, it always works.", "cites": ["R77"]},     # not given
                {"slot": "part", "text": "Cambie 42EF-D2MPAK-F4 de la ubicación A-03-2." if es else
                 "Swap 42EF-D2MPAK-F4 from bin A-03-2.", "cites": part},
            ]
            return LLMResponse(text=json.dumps({"lines": lines}), model="fake-1", usage=Usage(400, 90))
        e = sorted(ids)
        return LLMResponse(text=json.dumps({"sentences": [
            {"text": "The filler stopped with F-231: bottles falling at the infeed.", "cites": [e[1]]},
            {"text": "Cleaning the reflector cleared it.", "cites": [e[2]]},
            {"text": "Swapping the 1756-IF16 card fixed it.", "cites": [e[2]]},                    # invented part
        ]}), model="fake-1", usage=Usage(300, 60))


def test_every_stop_solved_once(engine, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from store import audit, incidents as inc, line_hub, lines, machines, plants, tenant_session

    from api.core.auth import Principal
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.deps import require
    from api.routes import job_notes

    with engine.begin() as conn:
        t = conn.execute(text("insert into tenant (name) values ('Bottling Co (synthetic)') returning id")).scalar_one()
        users = {}
        for name in ("raj", "tech", "lucia"):
            u = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                         {"t": t, "u": u})
            users[name] = u

    # 1. last month's fix, the spare on the shelf, the LOTO procedure
    with tenant_session(engine, t, users["raj"]) as s:
        ln = lines.create(s, plants.create(s, "Plant 1").id, "Bottling line 1")
        m = machines.create(s, ln.id, "Filler 1", oem="Krones", model="Modulfill")
        last = inc.create(s, inc.IncidentIn(title="Filler stopped: infeed jam", machine_id=m.id, fault_code="F-231",
                                            started_at=datetime.now(timezone.utc) - timedelta(days=30)))
        inc.add_event(s, last.id, inc.EventIn(kind="part_used", data={"catalog": "42EF-D2MPAK-F4", "qty": 1}))
        inc.set_status(s, last.id, "resolved", fix_text="Replaced the infeed photo-eye")
        s.conn.execute(text("insert into storeroom_item (tenant_id, raw_part_number, quantity, bin) values "
                            "(:t, '42EF-D2MPAK-F4', 2, 'A-03-2')"), {"t": t})
        audit.put_template(s, m.id, [audit.EnergySourceIn("electrical", "Main disconnect", "Q1, panel +A1", "Lock"),
                                     audit.EnergySourceIn("pneumatic", "Air", "V1 dump valve", "Bleed to 0 bar")])
    # 2. 02:00, it stops again
    with tenant_session(engine, t, users["tech"]) as s:
        stop = inc.create(s, inc.IncidentIn(title="Filler stopped: F-231", machine_id=m.id, fault_code="f231"))

    who = {"p": None}
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    llm = Scripted()
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    for scope in ("plant:read", "plant:write"):
        app.dependency_overrides[require(scope)] = lambda: who["p"]
    for route in job_notes.router.routes:
        for dep in getattr(getattr(route, "dependant", None), "dependencies", []):
            if dep.name == "principal":
                app.dependency_overrides[dep.call] = lambda: who["p"]
    app.dependency_overrides[job_notes.get_job_notes_llm] = lambda: llm
    app.include_router(job_notes.router)
    c = TestClient(app, raise_server_exceptions=False)

    def as_(name):
        who["p"] = Principal(kind="user", user_id=str(users[name]), tenant_id=str(t), scopes=SCOPES)
        return c

    b = as_("tech").get(f"/incidents/{stop.id}/job-brief").json()
    slots = [x["slot"] for x in b["lines"]]
    assert slots == ["meaning", "fixes", "part", "safety"] and len(slots) <= 5
    given = {x["ref"] for x in b["records"]}
    for line in b["lines"]:
        assert line["cites"] and set(line["cites"]) <= given, line             # never a record it was not given
    by = {x["slot"]: x for x in b["lines"]}
    assert by["fixes"]["origin"] == "rules" and "Replaced the infeed photo-eye" in by["fixes"]["text"]
    assert by["part"]["origin"] == "ai" and "A-03-2" in by["part"]["text"]
    assert "LOTO" in by["safety"]["text"] and by["safety"]["origin"] == "rules"
    assert any("cites no record" in d for d in b["dropped"])
    assert all("loto_template" not in call["prompt"] for call in llm.calls)    # safety is never AI-written

    # 3. fixed, resolved; the draft is not in line main
    with tenant_session(engine, t, users["tech"]) as s:
        inc.add_event(s, stop.id, inc.EventIn(kind="observation", text="Bottles falling at the infeed"))
        inc.add_event(s, stop.id, inc.EventIn(kind="action", text="Cleaned the reflector", result="worked"))
        inc.set_status(s, stop.id, "resolved", fix_text="Cleaned the reflector")
    d = as_("tech").post(f"/incidents/{stop.id}/job-summary/draft", json={}).json()
    draft = d["summary"]
    assert draft["status"] == "draft" and draft["origin"] == "ai" and 2 <= len(draft["sentences"]) <= 4
    assert "1756-IF16" not in draft["draft_text"] and len(d["dropped"]) == 1
    with tenant_session(engine, t, users["tech"]) as s:
        assert not any("reflector" in (x.body or "").lower() for x in line_hub.line_main(s, ln.id).items)

    # 4. one tap: confirm with a small edit -> filed to line main under the machine and fault
    text_ = draft["draft_text"] + " Reflector was dusty from the labeller."
    conf = as_("tech").post(f"/job-summaries/{draft['id']}/confirm", json={"your_name": "Sam", "text": text_}).json()
    assert conf["status"] == "confirmed" and conf["filed"] and conf["edited"]
    with tenant_session(engine, t, users["lucia"]) as s:          # anyone on the line reads line main
        items = [x for x in line_hub.line_main(s, ln.id).items if "dusty from the labeller" in (x.body or "")]
        assert len(items) == 1 and items[0].machine_id == m.id and "job-fix:f231" in items[0].tags
        assert items[0].approver_name == "Sam"

    # 5. next week, in Spanish: the brief cites the confirmed summary
    with tenant_session(engine, t, users["lucia"]) as s:
        again = inc.create(s, inc.IncidentIn(title="Llenadora parada: F-231", machine_id=m.id, fault_code="F-231"))
    b = as_("lucia").get(f"/incidents/{again.id}/job-brief", params={"language": "es-MX"}).json()
    by = {x["slot"]: x for x in b["lines"]}
    assert b["language"] == "es" and "Spanish" in llm.calls[-1]["system"]
    assert "dusty from the labeller" in by["fixes"]["text"]
    cited = {x["ref"]: x for x in b["records"]}
    assert any(cited[r]["href"] == conf["line_main_href"] for r in by["fixes"]["cites"])
    assert "42EF-D2MPAK-F4" in by["part"]["text"]
    assert "bloqueo y etiquetado" in by["safety"]["text"] and "lock out" in by["safety"]["source_text"]
