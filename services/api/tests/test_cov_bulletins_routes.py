"""Coverage for api.routes.bulletins over an in-memory store.bulletins (tenant-keyed) and stubbed fix sources."""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
import store.bulletins as sb
import store.fault_codes as fault_codes
import store.incidents as incidents
import store.oem as oem
import store.sops as sops

from api.routes import bulletins as routes
from cov267_api import install_session, make_client
from v3_harness import TENANT_B, USER_B, principal

NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
MACHINE = uuid4()
MACHINE_B = uuid4()


def mk_bulletin(data):
    return sb.Bulletin(id=uuid4(), source=data.get("source", "manual"), oem_publication_id=None, oem=data["oem"],
                       model=data.get("model"), title=data["title"], summary=data.get("summary"), action=None, url=None,
                       severity=data.get("severity", "advisory"), published_on=None, firmware_fix=None,
                       part_numbers=tuple(data.get("part_numbers", ())), fault_codes=tuple(data.get("fault_codes", ())),
                       created_at=NOW, alert_text=f"{data['oem']}: {data['title']}")


class FakeBulletins:
    def __init__(self):
        self.b = {}
        self.m = {}

    def create(self, s, b, *, source="manual"):
        row = mk_bulletin({**b.__dict__, "source": source})
        self.b.setdefault(s.tenant_id, []).append(row)
        return row

    def import_rows(self, s, data):
        errors = [(i + 1, "bad row") for i, r in enumerate(data) if not r.get("title")]
        if errors:
            return sb.ImportResult(created=[], errors=errors)
        return sb.ImportResult(created=[self.create(s, N(**{"oem": r["oem"], "title": r["title"]})) for r in data])

    def list(self, s, *, cursor=None, limit=None):
        items = self.b.get(s.tenant_id, [])
        start = int(cursor or 0)
        chunk = items[start:start + limit]
        nxt = str(start + limit) if start + limit < len(items) else None
        return store.Page(items=chunk, next_cursor=nxt)

    def match_for(self, s, bul, machine_id=MACHINE):
        m = sb.Match(id=uuid4(), bulletin=bul, machine_id=machine_id, machine_name="Filler", line_id=None, matched_on="model",
                     catalog_number=None, device_id=None, alert_text=bul.alert_text, status="open", decided_at=None,
                     created_at=NOW)
        self.m.setdefault(s.tenant_id, []).append(m)
        return m

    def run_match(self, s):
        made = [self.match_for(s, b) for b in self.b.get(s.tenant_id, [])]
        return sb.MatchRun(synced=2, bulletins=len(made), machines=1, created=made)

    def list_matches(self, s, *, status="open", cursor=None, limit=None):
        items = [m for m in self.m.get(s.tenant_id, []) if status is None or m.status == status]
        return store.Page(items=items[:limit], next_cursor=None)

    def for_machine(self, s, machine_id, *, status="open", fault_code=None):
        return [m for m in self.m.get(s.tenant_id, []) if m.machine_id == machine_id
                and (status is None or m.status == status)]

    def decide(self, s, match_id, status):
        for m in self.m.get(s.tenant_id, []):
            if m.id == match_id:
                if m.status != "open":
                    raise store.StoreInvalidTransition("already decided")
                new = sb.Match(**{**m.__dict__, "status": status, "decided_at": NOW})
                self.m[s.tenant_id][self.m[s.tenant_id].index(m)] = new
                return new
        raise store.StoreNotFound("bulletin alert not found")


@pytest.fixture
def env(monkeypatch):
    fake = FakeBulletins()
    for n in ("create", "import_rows", "list", "run_match", "list_matches", "for_machine", "decide"):
        monkeypatch.setattr(sb, n, getattr(fake, n))
    install_session(monkeypatch)
    c, who = make_client(routes.router)
    return c, who, fake


def test_create_list_and_cursor(env):
    c, _, _ = env
    for i in range(3):
        r = c.post("/bulletins", json={"oem": "Krones", "title": f"B{i}", "part_numbers": ["A1"]})
        assert r.status_code == 201, r.text
    page = c.get("/bulletins", params={"limit": 2}).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = c.get("/bulletins", params={"limit": 2, "cursor": page["next_cursor"]}).json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None


def test_bulletins_are_per_tenant(env):
    c, who, _ = env
    c.post("/bulletins", json={"oem": "Krones", "title": "Secret"})
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get("/bulletins").json()["items"] == []


def test_import_rows_csv_and_errors(env):
    c, _, _ = env
    ok = c.post("/bulletins/import", json={"rows": [{"oem": "Krones", "title": "T1"}]}).json()
    assert ok["created"] == 1 and ok["errors"] == []
    bad = c.post("/bulletins/import", json={"rows": [{"oem": "Krones", "title": ""}]}).json()
    assert bad["created"] == 0 and bad["errors"][0] == {"row": 1, "message": "bad row"}
    csv = "oem,model,title,part_numbers,fault_codes\nKrones,M1,Hello,1756-L83E|1756-L73,F1;F2\n"
    assert c.post("/bulletins/import", json={"csv": csv}).json()["created"] == 1


def test_import_needs_exactly_one_source(env):
    c, _, _ = env
    assert c.post("/bulletins/import", json={}).status_code == 422
    assert c.post("/bulletins/import", json={"rows": [], "csv": "x"}).status_code == 422


def test_match_alerts_and_decision_flow(env):
    c, who, _ = env
    c.post("/bulletins", json={"oem": "Krones", "title": "Recall"})
    run = c.post("/bulletins/match").json()
    assert run == {"synced_from_oem": 2, "bulletins": 1, "machines": 1, "alerts_created": 1}
    alerts = c.get("/bulletin-alerts").json()["items"]
    assert len(alerts) == 1 and alerts[0]["status"] == "open"
    aid = alerts[0]["id"]
    assert [x["id"] for x in c.get(f"/machines/{MACHINE}/bulletins").json()["items"]] == [aid]
    assert c.get(f"/machines/{MACHINE_B}/bulletins").json()["items"] == []
    d = c.post(f"/bulletin-alerts/{aid}/decision", json={"status": "acknowledged"})
    assert d.status_code == 200 and d.json()["status"] == "acknowledged"
    assert c.post(f"/bulletin-alerts/{aid}/decision", json={"status": "dismissed"}).status_code == 409
    assert c.get("/bulletin-alerts").json()["items"] == []
    assert len(c.get("/bulletin-alerts", params={"status": "acknowledged"}).json()["items"]) == 1
    assert c.post(f"/bulletin-alerts/{uuid4()}/decision", json={"status": "dismissed"}).status_code == 404
    assert c.post(f"/bulletin-alerts/{aid}/decision", json={"status": "open"}).status_code == 422
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.post(f"/bulletin-alerts/{aid}/decision", json={"status": "dismissed"}).status_code == 404
    assert c.get("/bulletin-alerts", params={"status": "acknowledged"}).json()["items"] == []


def test_scopes(env):
    c, who, _ = env
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.post("/bulletins", json={"oem": "K", "title": "t"}).status_code == 403
    assert c.post("/bulletins/import", json={"rows": []}).status_code == 403
    assert c.post("/bulletins/match").status_code == 403
    assert c.post(f"/bulletin-alerts/{uuid4()}/decision", json={"status": "dismissed"}).status_code == 403
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get("/bulletins").status_code == 403
    assert c.get("/bulletin-alerts").status_code == 403
    assert c.get(f"/machines/{MACHINE}/bulletins").status_code == 403
    assert c.get(f"/machines/{MACHINE}/fixes").status_code == 403


# ---- fixes ----------------------------------------------------------------------------------------------------

def test_fixes_422_on_codeless_text_and_bad_limit(env):
    c, _, _ = env
    assert c.get(f"/machines/{MACHINE}/fixes", params={"code": "--"}).status_code == 422
    assert c.get(f"/machines/{MACHINE}/fixes", params={"limit": 0}).status_code == 422


def test_fixes_use_the_overridable_loader(env):
    c, _, fake = env
    c.app.dependency_overrides[routes.get_fix_loader] = lambda: (lambda principal, machine_id, code: routes.FixInputs())
    r = c.get(f"/machines/{MACHINE}/fixes", params={"code": "  "})
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["code"] is None


def test_default_loader_runs_through_tenant_db(env, monkeypatch):
    c, _, _ = env
    seen = {}
    monkeypatch.setattr(routes, "load_fix_inputs", lambda s, m, code, t: seen.update(t=t, code=code) or routes.FixInputs())
    assert c.get(f"/machines/{MACHINE}/fixes", params={"code": "F001"}).status_code == 200
    assert seen["code"] == "F001"


class FakeMachines:
    def get(self, s, id_):
        if id_ != MACHINE:
            raise store.StoreNotFound("machine")
        return N(id=id_, model="M1")


def _incident(i, **kw):
    base = dict(id=uuid4(), title="Jam", fault_code="F001", fix_text="Replaced belt", status="resolved", machine_id=MACHINE,
                resolved_at=NOW, closed_at=None, updated_at=NOW)
    base.update(kw)
    return N(incident=N(**{**base}), reasons=kw.pop("reasons", []))


def test_load_fix_inputs_ranks_every_source(monkeypatch):
    monkeypatch.setattr(store, "machines", FakeMachines())
    monkeypatch.setattr(oem, "machine_fault_codes", lambda s, m, code: [
        N(publication_id=uuid4(), code="F001", oem_name="Krones", meaning="Overload", causes=["belt"], remedy="Replace", model="M1")])
    monkeypatch.setattr(fault_codes, "lookup", lambda s, m, code: [
        N(id=uuid4(), code="F001", origin="ai", document_filename="man.pdf", meaning="x", causes=[], remedy=None,
          source_document_id=uuid4(), page=3, quote="q"),
        N(id=uuid4(), code="F001", origin="weird", document_filename=None, meaning="y", causes=[], remedy=None,
          source_document_id=None, page=None, quote=None)])
    ok = _incident(1)
    other_machine_same_model = _incident(2, machine_id=uuid4(), reasons=["Same model M1"])
    other_machine_other_model = _incident(3, machine_id=uuid4(), reasons=["Similar title"])
    no_fix = _incident(4, fix_text=None)
    still_open = _incident(5, status="open")
    ok.reasons = ["Same machine"]
    other_machine_same_model.reasons = ["Same model M1"]
    monkeypatch.setattr(incidents, "list_similar", lambda s, m, code, x, limit: [
        ok, other_machine_same_model, other_machine_other_model, no_fix, still_open])
    monkeypatch.setattr(incidents, "list_events", lambda s, iid, kinds: [
        N(result="did_not_work", superseded_by=None), N(result="worked", superseded_by=None),
        N(result="did_not_work", superseded_by=uuid4())])
    monkeypatch.setattr(routes, "_manual_hits", lambda s, m, code, t: [])
    monkeypatch.setattr(sops, "for_fault", lambda s, machine_id, fault_code: [
        N(id=uuid4(), title="SOP", kind="troubleshoot", fault_code="F-001", version=2),
        N(id=uuid4(), title="General", kind="troubleshoot", fault_code=None, version=1)])
    monkeypatch.setattr(sb, "for_machine", lambda s, m, fault_code=None: [])
    inp = routes.load_fix_inputs(N(), MACHINE, "F001", TENANT_B)
    assert len(inp.oem) == 3 and {e.origin for e in inp.oem} == {"oem", "ai", "rule"}
    assert len(inp.plant) == 2 and inp.plant[0].failed_tries == 1
    out = routes.fixes_out(MACHINE, "F001", inp, 30)
    assert out.items and out.counts
    assert [s.same_code for s in out.sops] == [True, False]


def test_load_fix_inputs_missing_machine_is_404_and_sections_degrade(monkeypatch, env):
    c, _, _ = env
    monkeypatch.setattr(store, "machines", FakeMachines())

    def boom(*a, **k):
        raise RuntimeError("source down")

    for mod, name in ((oem, "machine_fault_codes"), (fault_codes, "lookup"), (incidents, "list_similar"),
                      (sops, "for_fault"), (sb, "for_machine")):
        monkeypatch.setattr(mod, name, boom)
    monkeypatch.setattr(routes, "_manual_hits", boom)
    inp = routes.load_fix_inputs(N(), MACHINE, "F001", "t")
    assert inp.oem == [] and inp.plant == [] and inp.manual == [] and inp.sops == [] and inp.bulletins == []
    assert routes.load_fix_inputs(N(), MACHINE, None, "t").bulletins == []
    with pytest.raises(store.StoreNotFound):
        routes.load_fix_inputs(N(), uuid4(), "F001", "t")
    r = c.get(f"/machines/{uuid4()}/fixes")
    assert r.status_code == 404


def test_load_fix_inputs_without_code_reads_machine_bulletins(monkeypatch):
    monkeypatch.setattr(store, "machines", FakeMachines())
    monkeypatch.setattr(incidents, "list_similar", lambda *a, **k: [])
    monkeypatch.setattr(sops, "for_fault", lambda s, machine_id, fault_code: [])
    monkeypatch.setattr(sb, "for_machine", lambda s, m: ["only-machine-form"])
    inp = routes.load_fix_inputs(N(), MACHINE, None, "t")
    assert inp.bulletins == ["only-machine-form"] and inp.oem == []


def test_manual_hits_finds_the_code_on_a_page(monkeypatch):
    doc = uuid4()
    monkeypatch.setattr(fault_codes, "machine_manuals", lambda s, m, limit: [
        N(storage_ref="ref1", document_id=doc, filename="Man.pdf"), N(storage_ref="bad", document_id=uuid4(), filename=None)])
    import jobqueue
    import parser.documents as pd

    class Docs:
        def get(self, ref, tenant):
            if ref == "bad":
                raise OSError("gone")
            return b"pdf"

    monkeypatch.setattr(jobqueue, "get_documents", lambda: Docs())
    page = N(number=7, lines=["intro", "F-001: Overload trip", "F-001 again"])
    monkeypatch.setattr(pd, "read_pdf", lambda raw: N(pages=[page]))
    hits = routes._manual_hits(N(), MACHINE, "F001", "t")
    assert len(hits) == 1 and hits[0].page == 7 and hits[0].title == "Man.pdf"
    assert routes._manual_hits(N(), MACHINE, "--", "t") == []
