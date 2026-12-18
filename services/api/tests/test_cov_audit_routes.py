"""Coverage for api.routes.audit (brief 267). No Postgres: a tenant-scoped audit fake using the real dataclasses,
filters, CSV writer and clause table of store.audit."""
from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace as N

import pytest
import store
from store import audit
from store.errors import StoreInvalidInput
from store.pagination import Page

from api.routes import audit as routes
from v3_harness import TENANT_A, TENANT_B, USER_B, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


def _entry(i, tenant, **kw):
    d = dict(id=i, at=NOW, user_id=None, action="problem_report.approved", source="api", line_id=None, machine_id=None,
             target_table="problem_report", target_id="1", method="POST", route="/x", status_code=200,
             request_id="r1", detail={"a": 1})
    d.update(kw)
    return tenant, audit.AuditEntry(**d)


class FakeAudit:
    AuditFilter, EVIDENCE_CLAUSES, EXPORT_MAX_ROWS = audit.AuditFilter, audit.EVIDENCE_CLAUSES, audit.EXPORT_MAX_ROWS
    to_csv = staticmethod(audit.to_csv)

    def __init__(self):
        self.entries = []
        self.filters = []
        self.settings = {}
        self.export_rows = 0

    def _visible(self, s, f):
        self.filters.append(f)
        if f is not None:
            f.check()
        return [e for t, e in self.entries if t == s.tenant_id
                and (f is None or f.line_id is None or e.line_id == f.line_id)
                and (f is None or f.q is None or f.q in (e.action or "") or f.q in (e.route or ""))]

    def search(self, s, f=None, cursor=None, limit=None):
        rows = self._visible(s, f)
        start = int(cursor) if cursor else 0
        chunk = rows[start:start + (limit or 50)]
        more = start + len(chunk) < len(rows)
        return Page(items=chunk, next_cursor=str(start + len(chunk)) if more else None)

    def iter_entries(self, s, f=None, max_rows=audit.EXPORT_MAX_ROWS):
        yield from self._visible(s, f)[:max_rows]

    def get_settings(self, s):
        return self.settings.get(s.tenant_id, audit.ComplianceSettings())

    def put_settings(self, s, *, audit_retention_days=None, loto_retention_days=None):
        cur = self.get_settings(s)
        if audit_retention_days is not None and audit_retention_days < 365:
            raise StoreInvalidInput("never under 365 days")
        new = audit.ComplianceSettings(audit_retention_days or cur.audit_retention_days,
                                       loto_retention_days or cur.loto_retention_days, uuid.UUID(s.user_id), NOW)
        self.settings[s.tenant_id] = new
        return new

    def line_evidence(self, s, line_id):
        clause = audit.EVIDENCE_CLAUSES["sop"][0]
        return audit.LineEvidence(line_id=line_id, items=[
            audit.EvidenceItem("sop", "s1", "=Fill SOP", "approved", 2, True, NOW, None, (clause,)),
            audit.EvidenceItem("sop", "s2", "Draft SOP", "draft", 1, False, None, None, (clause,))],
            sources={"sop": "ok", "pfmea": "not_installed"})

    def export_tenant(self, s):
        docs = [{"id": "d1", "filename": "a b.pdf", "storage_path": "ref-1", "size_bytes": 3},
                {"id": "d2", "filename": "gone.pdf", "storage_path": "ref-2", "size_bytes": 3},
                {"id": "d3", "filename": "x.pdf", "storage_path": None, "size_bytes": 0}]
        return audit.TenantExport(exported_at=NOW, tables={"document": docs, "machine": [{"id": "m"}]},
                                  truncated=[], dropped_columns={"user": ["secret"]})


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    fa = FakeAudit()
    for name in ("search", "iter_entries", "get_settings", "put_settings", "line_evidence", "export_tenant"):
        monkeypatch.setattr(audit, name, getattr(fa, name))
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    s = N(tenant_id=who.current.tenant_id, user_id=who.current.user_id)
    line = store.lines.create(s, store.plants.create(s, "P").id, "L1")
    return c, who, fa, line


def test_search_filters_pages_and_validates(env):
    c, _, fa, line = env
    fa.entries = [_entry(i, TENANT_A, line_id=line.id if i % 2 else None) for i in range(1, 6)]
    fa.entries.append(_entry(99, TENANT_B))
    page = c.get("/audit", params={"limit": 2}).json()
    assert [e["id"] for e in page["items"]] == [1, 2] and page["next_cursor"] == "2"
    rest = c.get("/audit", params={"limit": 10, "cursor": "2"}).json()
    assert [e["id"] for e in rest["items"]] == [3, 4, 5] and rest["next_cursor"] is None       # tenant B's row never shows
    by_line = c.get("/audit", params={"line_id": str(line.id)}).json()["items"]
    assert [e["id"] for e in by_line] == [1, 3, 5]
    c.get("/audit", params={"since": "2026-11-01", "until": "2026-11-30", "action": "problem", "q": "x", "source": "api",
                            "user_id": str(uuid.uuid4()), "machine_id": str(uuid.uuid4())})
    f = fa.filters[-1]
    assert f.since == datetime(2026, 11, 1, tzinfo=timezone.utc) and f.until == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert f.action == "problem" and f.source == "api"
    assert c.get("/audit", params={"source": "ui"}).status_code == 422
    assert c.get("/audit", params={"limit": 0}).status_code == 422
    assert c.get("/audit", params={"limit": 501}).status_code == 422
    assert c.get("/audit", params={"q": "x" * 201}).status_code == 422
    assert c.get("/audit", params={"action": "x" * 121}).status_code == 422
    assert c.get("/audit", params={"since": "yesterday"}).status_code == 422
    assert c.get("/audit", params={"since": "2026-12-05", "until": "2026-12-01"}).status_code == 422   # since after until


def test_line_audit_is_404_for_another_tenants_line(env):
    c, who, fa, line = env
    fa.entries = [_entry(1, TENANT_A, line_id=line.id)]
    assert len(c.get(f"/lines/{line.id}/audit").json()["items"]) == 1
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.get(f"/lines/{line.id}/audit").status_code == 404
    assert c.get(f"/lines/{uuid.uuid4()}/audit").status_code == 404


def test_csv_export_is_formula_safe_and_flags_truncation(env, monkeypatch):
    c, _, fa, _ = env
    fa.entries = [_entry(1, TENANT_A, action="=cmd|' /C calc'!A0"), _entry(2, TENANT_A)]
    r = c.get("/audit/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.headers["x-truncated"] == "false" and r.headers["cache-control"] == "no-store"
    assert "attachment" in r.headers["content-disposition"] and "'=cmd" in r.text
    monkeypatch.setattr(audit, "EXPORT_MAX_ROWS", 1)
    t = c.get("/audit/export.csv")
    assert t.headers["x-truncated"] == "true" and t.text.count("\r\n") == 2          # header + one row


def test_compliance_settings_roundtrip_and_floor(env):
    c, who, fa, _ = env
    assert c.get("/settings/compliance").json()["audit_retention_days"] == audit.DEFAULT_RETENTION_DAYS
    b = c.put("/settings/compliance", json={"audit_retention_days": 400}).json()
    assert b["audit_retention_days"] == 400 and b["min_retention_days"] == 365 and b["updated_at"]
    for bad in ({"audit_retention_days": 364}, {"loto_retention_days": 36501}, {"audit_retention_days": "a year"}):
        assert c.put("/settings/compliance", json=bad).status_code == 422
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.get("/settings/compliance").json()["audit_retention_days"] == audit.DEFAULT_RETENTION_DAYS


def test_evidence_counts_only_approved_records(env):
    c, _, _, line = env
    b = c.get(f"/lines/{line.id}/evidence").json()
    assert [i["approved"] for i in b["items"]] == [True, False]
    cov = {(x["standard"], x["clause"]): x["records"] for x in b["coverage"]}
    sop0 = audit.EVIDENCE_CLAUSES["sop"][0]
    assert cov[(sop0.standard, sop0.clause)] == 1 and sum(cov.values()) == 1
    assert {s["state"] for s in b["sources"]} == {"ok", "not_installed"}
    standards = [x["standard"] for x in b["coverage"]]
    assert standards == sorted(standards)


def test_evidence_zip_has_the_five_files_and_safe_cells(env):
    c, _, fa, line = env
    fa.entries = [_entry(1, TENANT_A, line_id=line.id)]
    r = c.get(f"/lines/{line.id}/evidence.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["README.txt", "audit.csv", "clauses.csv", "evidence.json", "index.csv"]
    assert "L1" in z.read("README.txt").decode() and "'=Fill SOP" in z.read("index.csv").decode()
    assert json.loads(z.read("evidence.json"))["line_id"] == str(line.id)
    assert "problem_report.approved" in z.read("audit.csv").decode()
    assert c.get(f"/lines/{uuid.uuid4()}/evidence.zip").status_code == 404


def test_tenant_export_zips_tables_files_and_a_manifest(env, monkeypatch):
    c, who, _, _ = env

    class Docs:
        def get(self, ref, tenant):
            if ref == "ref-1":
                assert tenant == who.current.tenant_id
                return b"PDF"
            raise FileNotFoundError(ref)

    import jobqueue
    monkeypatch.setattr(jobqueue, "get_documents", lambda: Docs())
    r = c.post("/tenant/export")
    assert r.status_code == 200 and "tenant-export-" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "tables/document.json" in names and "tables/machine.json" in names and "files/d1_a_b.pdf" in names
    m = json.loads(z.read("manifest.json"))
    assert m["tables"] == {"document": 3, "machine": 1} and m["dropped_columns"] == {"user": ["secret"]}
    included = {f["document_id"]: f["included"] for f in m["files"]}
    assert included == {"d1": True, "d2": False, "d3": False}
    assert z.read("files/d1_a_b.pdf") == b"PDF"


def test_tenant_export_without_object_storage_still_lists_tables(env, monkeypatch):
    c, _, _, _ = env
    import jobqueue

    def boom():
        raise RuntimeError("no storage")

    monkeypatch.setattr(jobqueue, "get_documents", boom)
    z = zipfile.ZipFile(io.BytesIO(c.post("/tenant/export").content))
    assert all(f["included"] is False for f in json.loads(z.read("manifest.json"))["files"])


def test_tenant_export_respects_the_size_cap(env, monkeypatch):
    c, _, _, _ = env

    class Docs:
        def get(self, ref, tenant):
            return b"PDF"

    import jobqueue
    monkeypatch.setattr(jobqueue, "get_documents", lambda: Docs())
    monkeypatch.setattr(routes, "EXPORT_MAX_FILE_BYTES", 2)
    z = zipfile.ZipFile(io.BytesIO(c.post("/tenant/export").content))
    assert all(f["included"] is False for f in json.loads(z.read("manifest.json"))["files"])


def test_csv_helper_quotes_every_formula_starter():
    out = routes._csv([["=a", "+b", "-c", "@d", "ok", 5, None]])
    assert out == "'=a,'+b,'-c,'@d,ok,5,\r\n"
