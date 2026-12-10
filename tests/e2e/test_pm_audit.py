"""E2E (brief 156): the CMMS sync's preventive work orders become PM tasks (brief 94) -> the same work orders,
the line's stops and the machines' manuals run through rules.pm_audit on every machine -> one table, machine by
machine: a stop for a covered fault 3 days after a PM (failure despite PM), a PM that found nothing 6 times in a
row (stretch, capped by the manual), completion below 80 %, an interval longer than the manual's (page cited), and
"OEM interval not found" where no manual states one -> AI summarises in two sentences citing flag ids, and a
summary that cites nothing is dropped -> the inbox adapter (brief 154) turns each flag into one deduped card.
Nothing is written to the CMMS and no task changes.

Scripted model only (no network), in-memory store stand-ins (services/api/tests).
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

END = datetime(2026, 12, 1, tzinfo=timezone.utc)


class WorkOrders:
    """store.work_orders stand-in: the CMMS copies, newest first."""

    def __init__(self):
        self.rows = []

    def add(self, machine_id, at, description, *, ext, kind="preventive", closed=True, part=None, code=None):
        self.rows.append(SimpleNamespace(
            id=uuid4(), machine_id=machine_id, external_id=ext, opened_at=at - timedelta(hours=1),
            closed_at=at if closed else None, description=description, failure_code=code, part_ref=part,
            raw_part_ref=part, type=kind))

    def list_by_machine(self, s, machine_id, cursor=None, limit=None):
        items = sorted((w for w in self.rows if str(w.machine_id) == str(machine_id)), key=lambda w: w.opened_at,
                       reverse=True)
        return SimpleNamespace(items=items, next_cursor=None)


class SummaryLLM:
    def __init__(self, bodies):
        self.bodies = list(bodies)
        self.prompts = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        self.prompts.append(messages[0].text)
        return LLMResponse(text=json.dumps(self.bodies.pop(0)), model="fake-model-1", usage=Usage(300, 60))


@pytest.fixture
def env(monkeypatch):
    import store
    from pm_plans_fake import FakePmPlans
    from v3_harness import FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

    from api.routes import pm

    db = install_fake_store(monkeypatch)
    repo = FakePmPlans(db)
    wos = WorkOrders()
    monkeypatch.setattr(store, "pm_plans", repo, raising=False)
    monkeypatch.setattr(store, "work_orders", wos, raising=False)
    c, who = make_client(pm.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    llm = SummaryLLM([])
    c.app.dependency_overrides[pm.get_pm_llm] = lambda: llm
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    ms = {n: store.machines.create(s, line.id, n).id for n in ("Palletizing robot", "Stretch wrapper", "Case packer")}
    manuals = {str(ms["Palletizing robot"]): [pm.pm_audit.PmAuditManualPage(
        document_id="manual-pal", page=7, filename="palletizer.pdf",
        text="Maintenance intervals\nInspect gripper vacuum cups every 6 weeks\nInspect toothed belt tension every 3 months")],
        str(ms["Case packer"]): [pm.pm_audit.PmAuditManualPage(document_id="manual-cp", page=2,
                                                                 text="Glue system: see section 4")]}
    monkeypatch.setattr(pm, "_audit_manual_pages", lambda p, m: (manuals.get(str(m), []), []))
    return c, repo, wos, llm, s, line.id, ms


def test_line_pm_audit_flags_with_records_then_cited_summary(env):
    c, repo, wos, llm, s, line, ms = env
    pal, wrap, cp = ms["Palletizing robot"], ms["Stretch wrapper"], ms["Case packer"]

    # 1. The CMMS sync brought preventive work orders; brief 94 turns them into PM tasks (one per description)
    def pm(machine, days, desc, **kw):
        at = END - timedelta(days=days)
        repo.add_preventive(s, machine, at, desc)
        wos.add(machine, at, desc, ext=kw.pop("ext", f"PM-{str(machine)[:4]}-{days}"), **kw)

    for d in (2, 16, 30, 44, 58, 72, 86):
        pm(wrap, d, "Inspect film carriage")                     # every 14 days, never finds anything
    for d in (10, 40, 70, 100, 130, 160):
        pm(pal, d, "Inspect gripper vacuum cups")                # every 30 days, nothing found 6 times in a row
    for d in (5, 65):
        pm(cp, d, "Clean glue nozzles")                          # every 30 days on paper, 2 of 3 done ...
    pm(cp, 95, "Clean glue nozzles", part="NZ-12")
    pm(cp, 125, "Clean glue nozzles")
    wos.add(wrap, END - timedelta(days=20), "Replace film cutter", ext="CM-1", kind="corrective")
    cm = c.post(f"/lines/{line}/pm/tasks/from-cmms").json()
    assert cm["created"] == 3
    tasks = {t["title"]: t for t in cm["tasks"]}
    # a person adds the fault the wrapper PM is meant to catch, and a belt PM that runs every 6 months
    r = c.patch(f"/pm/tasks/{tasks['Inspect film carriage']['id']}", json={"fault_codes": ["W-7"]})
    assert r.status_code == 200
    c.post(f"/lines/{line}/pm/tasks", json={"machine_id": str(pal), "title": "Inspect belt tension",
                                            "kind": "inspection", "interval_days": 180})
    # 2. A film break 3 days after the wrapper PM of day 30, and one 10 days after another (not flagged)
    repo.add_failure(s, wrap, END - timedelta(days=27), code="W-7", label="Film break")
    repo.add_failure(s, wrap, END - timedelta(days=48), code="W-7", label="Film break")
    # case packer PM skipped: open work order, never closed
    wos.add(cp, END - timedelta(days=35), "Clean glue nozzles", ext="PM-open", closed=False)

    # 3. The audit: one table, machine by machine, each flag with its records
    out = c.get(f"/lines/{line}/pm/audit", params={"until": END.isoformat()}).json()
    rows = {m["machine_name"]: m for m in out["audit"]["machines"]}
    flags = {(m, f["kind"]): f for m, a in rows.items() for f in a["flags"]}
    assert [m["machine_name"] for m in out["audit"]["machines"]][0] in ("Palletizing robot", "Stretch wrapper")

    despite = flags[("Stretch wrapper", "failure_despite_pm")]
    assert despite["rule_id"] == "PMA-2" and "3 days" in despite["why"]
    assert {e["kind"] for e in despite["evidence"]} == {"task", "pm_done", "stop"}
    assert rows["Stretch wrapper"]["suggested_change"] == despite["suggested_change"]

    never = flags[("Palletizing robot", "never_finds")]
    assert never["proposed_interval_days"] == 42 and "p. 7" in never["suggested_change"]   # capped by the manual
    longer = flags[("Palletizing robot", "longer_than_oem")]
    page = next(e for e in longer["evidence"] if e["kind"] == "manual_page")
    assert (page["document_id"], page["page"], page["quote"]) == (
        "manual-pal", 7, "Inspect toothed belt tension every 3 months")
    assert longer["proposed_interval_days"] == 90

    low = flags[("Case packer", "low_completion")]
    assert low["rule_id"] == "PMA-1" and "2 of 3" in low["why"]
    assert ("Case packer", "never_finds") not in flags                     # a part was used, streak broken
    assert {c_["status"] for c_ in rows["Case packer"]["oem_checks"]} == {"not_found"}
    assert rows["Case packer"]["oem_checks"][0]["message"] == "OEM interval not found"
    assert out["audit"]["counts"]["machines_flagged"] == 3

    # 4. AI explains in two sentences citing the flags; it never decides one
    ids = {f["kind"]: f["id"] for f in rows["Stretch wrapper"]["flags"]}
    llm.bodies += [
        {"summary": f"The stretch wrapper had a film break 3 days after its PM [{ids['failure_despite_pm']}]. "
                    f"The palletizer belt check runs longer than its manual [{longer['id']}].",
         "cites": [ids["failure_despite_pm"], longer["id"]]},
        {"summary": "Everything on this line looks fine.", "cites": []},
    ]
    summ = c.post(f"/lines/{line}/pm/audit/summary", json={"until": END.isoformat()}).json()
    assert summ["ai_status"] == "ok" and len(summ["cites"]) == 2 and summ["label"].startswith("AI suggestion")
    assert f"[{longer['id']}]" in llm.prompts[0]
    dropped = c.post(f"/lines/{line}/pm/audit/summary", json={"until": END.isoformat()}).json()
    assert dropped["ai_status"] == "failed" and dropped["text"] is None

    # 5. The inbox adapter (brief 154): one card per flag, deduped by rule + machine + task, citing records
    from rules import pm_audit

    from api.routes.pm import PmAuditOut

    cards = pm_audit.to_suggestions(PmAuditOut.model_validate(out).audit, line_id=str(line))
    assert len(cards) == sum(len(a["flags"]) for a in rows.values())
    assert len({x.dedupe_key for x in cards}) == len(cards) and all(x.cites for x in cards)

    # 6. Read-only: no task changed, nothing exported
    after = {t["title"]: t for t in c.get(f"/lines/{line}/pm/tasks").json()["items"]}
    assert after["Inspect belt tension"]["interval_days"] == 180
    assert after["Inspect gripper vacuum cups"]["interval_days"] == tasks["Inspect gripper vacuum cups"]["interval_days"]
