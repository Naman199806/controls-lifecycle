"""E2E (brief 92): a fault code on the HMI -> the PLC logic behind it, with live values.

plant -> line -> machine -> upload the machine's L5X (worker parses it, devices land on the machine)
-> GET the fault trace for "E-104" without a collector (rungs, conditions resolved through aliases to
Local:1:I.Data.5 on the 1756-IB16 card, nothing evaluated) -> ask to watch: the condition tags go on the
collector watch list (reason fault_trace, 60 min; brief 91's store.live_watch, faked here when 91 is not on
main) -> the collector posts read-only samples through POST /collector/samples -> the trace now marks
XIO(Cap_Present) as causing the jam timer, with value timestamps -> an old sample shows as stale, never
current -> an ambiguous code lists both tags and picks nothing -> the explanation (no AI configured) cites
the rungs and carries lockout/tagout -> a machine with only a Siemens AML import gets "logic not imported".

In-memory store stand-ins (v3_harness, live_fake, process_fake, documents_fake); no Postgres, network or LLM.
The routers are mounted locally (api.main is lead-owned: integration note).
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "packages" / "parser" / "tests" / "fixtures" / "trace_capper_faults.L5X"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


class FakeLiveWatch:
    """Brief 91's watch-list contract: add(s, machine_id, tags, reason, ttl_minutes=None), list(s, machine_id)."""

    def __init__(self):
        self.rows: dict[tuple[str, str, str], dict] = {}

    def add(self, s, machine_id, tags, reason, ttl_minutes=None):
        now = datetime.now(timezone.utc)
        for t in tags:
            self.rows[(str(s.tenant_id), str(machine_id), t)] = {
                "tag": t, "reason": reason, "requested_by": s.user_id,
                "expires_at": now + timedelta(minutes=ttl_minutes) if ttl_minutes else None}

    def list(self, s, machine_id):
        return [r for (tenant, mid, _), r in self.rows.items()
                if tenant == str(s.tenant_id) and mid == str(machine_id)]


@pytest.fixture
def flow(monkeypatch, tmp_path):
    import store
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore, configure_documents
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.routes import collector_ingest, fault_trace, jobs, machine_ingest, machines, plants
    from documents_fake import FakeDocuments
    from live_fake import install_fake_live
    from process_fake import install_fake_process
    from v3_harness import ALL_SCOPES, install_fake_store, make_client, principal

    class Docs(FakeDocuments):
        """Adds lookup by id, which the trace loader uses to re-read the machine's L5X."""
        def get(self, s, doc_id):
            for (tenant, _), row in self.rows.items():
                if row.id == doc_id and tenant == str(s.tenant_id):
                    return row
            raise store.StoreNotFound("document not found")

    db = install_fake_store(monkeypatch)
    proc = install_fake_process(monkeypatch, db)
    install_fake_live(monkeypatch, db, proc)
    watch = FakeLiveWatch()
    monkeypatch.setattr(store, "live_watch", watch, raising=False)
    monkeypatch.setattr(store, "documents", Docs())
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    docs = LocalDocumentStore(tmp_path)
    deps.configure(documents=docs)
    configure_documents(docs)
    client, who = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                              collector_ingest.router, fault_trace.router)
    client.app.dependency_overrides[fault_trace.get_explain_llm] = lambda: None
    who.current = principal(scopes=frozenset({*ALL_SCOPES, "ai:use"}))
    yield client, watch
    configure_documents(None)
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def _samples(c, mid, values, age_s=1.0):
    ts = (datetime.now(timezone.utc) - timedelta(seconds=age_s)).isoformat()
    r = c.post("/collector/samples", json={"source": "opcua", "machine_id": mid,
                                           "samples": [{"tag": t, "ts": ts, "value": v} for t, v in values.items()]})
    assert r.status_code == 200, r.text


def test_fault_code_to_plc_logic_with_live_values(flow):
    c, watch = flow
    pid = c.post("/plants", json={"name": "Bottling plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 3"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Capper 1"}).json()["id"]
    r = c.post(f"/machines/{mid}/ingest", files={"file": ("trace_capper_faults.L5X", FIXTURE.read_bytes())})
    assert r.status_code == 202, r.text
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"

    # 1. The logic behind E-104, before any collector is connected: cited rungs, no values
    t = c.get(f"/machines/{mid}/fault-trace", params={"code": "E-104"})
    assert t.status_code == 200, t.text
    t = t.json()
    assert t["status"] == "ok" and t["tag"] == "Flt_Capper_Jam" and t["matches"][0]["method"] == "tag_description"
    assert [(s["citation"], s["instruction"]) for s in t["setters"]] == [("MainProgram/Faults rung 1", "OTL")]
    assert [s["citation"] for s in t["resetters"]] == ["MainProgram/Faults rung 2"]
    up = t["upstream"][0]
    assert up["citation"] == "MainProgram/Faults rung 0" and up["feeds"] == "Jam_Tmr.DN"
    cap = up["conditions"][1]["operands"][0]
    assert (cap["address"], cap["module"], cap["catalog_number"]) == ("Local:1:I.Data.5", "DI_Slot1", "1756-IB16")
    assert cap["freshness"] == "not_live" and t["live"]["connected"] is False
    link = t["part_links"][0]
    assert link["module"] == "DI_Slot1" and link["device_id"]          # links to the machine's device page

    # 2. Watch: condition tags go on the collector's read-only watch list for 60 minutes
    w = c.post(f"/machines/{mid}/fault-trace/watch", json={"code": "E-104"}).json()
    assert w["available"] and w["ttl_minutes"] == 60
    from v3_harness import FakeSession, principal
    listed = watch.list(FakeSession(principal().tenant_id, principal().user_id), mid)
    assert {r["tag"] for r in listed} >= {"Flt_Capper_Jam", "Jam_Tmr.DN", "Capper_Running", "Cap_Present"}
    assert {r["reason"] for r in listed} == {"fault_trace"} and all(r["expires_at"] for r in listed)

    # 3. The collector reads those tags and posts samples: the trace evaluates the rungs
    _samples(c, mid, {"Flt_Capper_Jam": 1, "Jam_Tmr.DN": 1, "Capper_Running": 1, "Cap_Present": 0})
    t = c.get(f"/machines/{mid}/fault-trace", params={"code": "E-104"}).json()
    assert t["live"]["connected"] is True and t["fault_active"] is True
    up = t["upstream"][0]
    assert up["energized"] is True
    xio = up["conditions"][1]
    assert xio["text"] == "XIO Cap_Present" and xio["effect"] == "causing" and xio["operands"][0]["value"] == 0
    assert xio["operands"][0]["value_ts"] and xio["operands"][0]["freshness"] == "current"
    assert t["part_links"][0]["effect"] == "causing"
    snap = t["snapshot"]
    assert snap["kind"] == "fault_trace" and any(x["condition"] == "XIO Cap_Present" for x in snap["conditions"])

    # 4. A value older than 30 s is shown as stale, never as current (second capper, same program)
    mid2 = c.post(f"/lines/{lid}/machines", json={"name": "Capper 2"}).json()["id"]
    r = c.post(f"/machines/{mid2}/ingest", files={"file": ("capper2.L5X", FIXTURE.read_bytes())})
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"
    _samples(c, mid2, {"Capper_Running": 1}, age_s=5)
    _samples(c, mid2, {"Cap_Present": 0}, age_s=45)
    up2 = c.get(f"/machines/{mid2}/fault-trace", params={"code": "E-104"}).json()["upstream"][0]
    run, capc = up2["conditions"]
    assert run["effect"] == "causing" and capc["effect"] == "stale" and capc["passes"] is None
    assert capc["operands"][0]["freshness"] == "stale" and capc["operands"][0]["value"] == 0
    assert up2["energized"] is None

    # 5. An ambiguous code lists every candidate and picks nothing
    amb = c.get(f"/machines/{mid}/fault-trace", params={"code": "E-200"}).json()
    assert amb["status"] == "ambiguous" and amb["tag"] is None and len(amb["matches"]) == 2
    assert c.get(f"/machines/{mid}/fault-trace", params={"code": "E-200", "tag": "Flt_Guard"}).json()["status"] == "ok"

    # 6. Explanation without an AI provider: from the logic, cited, with lockout/tagout
    e = c.post(f"/machines/{mid}/fault-trace/explain", json={"code": "E-104"}).json()
    assert e["ai_status"] == "not_configured" and "MainProgram/Faults rung 1" in e["citations"]
    assert e["safety"][0]["key"] == "loto" and "XIO Cap_Present is true" in e["right_now"]


def test_siemens_machine_gets_logic_not_imported(flow):
    c, _ = flow
    pid = c.post("/plants", json={"name": "P"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "L"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "S7 filler"}).json()["id"]
    aml = ROOT / "packages" / "parser" / "tests" / "fixtures" / "s7_1500_line4.aml"
    r = c.post(f"/machines/{mid}/ingest", files={"file": ("line4.aml", aml.read_bytes())})
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"
    t = c.get(f"/machines/{mid}/fault-trace", params={"code": "E-104"}).json()
    assert t["status"] == "logic_not_imported" and "TIA Openness" in t["message"]
