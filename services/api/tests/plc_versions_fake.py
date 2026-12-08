"""In-memory stand-ins for ``store.plc_versions`` and the parts of ``store.documents`` / ``store.incidents`` the
PLC change routes use (brief 97), on top of v3_harness's FakeDB. Rows are kept per tenant so isolation is
observable; the real repository is covered by packages/store/tests/test_plc_versions_db.py.
"""
from __future__ import annotations

import builtins
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import store
import store.documents  # noqa: F401  (submodule; makes the attribute patchable)
from store import plc_versions as real
from store.errors import StoreInvalidInput, StoreInvalidTransition


def _now() -> datetime:
    return datetime.now(timezone.utc)


class FakeDocuments:
    def __init__(self):
        self.rows: dict[tuple[str, str], SimpleNamespace] = {}
        self.machine_docs: dict[str, list[UUID]] = {}           # machine id -> documents that sourced devices

    def create(self, s, kind, filename, sha256, size_bytes, storage_ref, uploaded_by=None):
        key = (str(s.tenant_id), sha256.lower())
        if key not in self.rows:
            self.rows[key] = SimpleNamespace(id=uuid4(), kind=kind, filename=filename, sha256=sha256.lower(),
                                             size_bytes=size_bytes, storage_ref=storage_ref, status="uploaded",
                                             uploaded_by=uploaded_by, created_at=_now(), tenant=str(s.tenant_id))
        return self.rows[key]

    def get(self, s, doc_id):
        for (tenant, _), row in self.rows.items():
            if row.id == doc_id and tenant == str(s.tenant_id):
                return row
        raise store.StoreNotFound("document not found")

    def get_by_sha256(self, s, sha):
        return self.rows.get((str(s.tenant_id), (sha or "").lower()))

    def list_by_machine(self, s, machine_id, cursor=None, limit=None):
        ids = self.machine_docs.get(str(machine_id), [])
        items = [r for r in self.rows.values() if r.id in ids and r.tenant == str(s.tenant_id)]
        return store.Page(items=items[: limit or 50], next_cursor=None)


@dataclass
class FakeIncidents:
    """Just enough of brief 88's store.incidents for attach: EventIn + add_event."""
    events: list[tuple[UUID, Any]] = field(default_factory=list)
    closed: set = field(default_factory=set)
    EventIn: Any = None

    def __post_init__(self):
        from store.incidents import EventIn
        self.EventIn = EventIn

    def add_event(self, s, incident_id, e):
        if incident_id in self.closed:
            raise StoreInvalidTransition("incident is closed")
        self.events.append((incident_id, e))


class FakePlcVersions:
    """Mirrors store.plc_versions (same function names, same dataclasses, same validation for the basics)."""

    SOURCES = real.SOURCES

    def __init__(self, db):
        self.db = db                                   # v3_harness FakeDB (machines, lines)
        self.versions: list[tuple[str, real.PlcVersion]] = []
        self.changes: list[tuple[str, real.PlcChange]] = []
        self.links: list[tuple[str, real.ChangeLink]] = []
        self.downtime: list[tuple[str, real.FaultEvent]] = []
        self.incidents: list[tuple[str, real.IncidentRef]] = []
        self.problem_reports: set[tuple[str, UUID]] = set()

    # -- helpers --
    @staticmethod
    def _mine(s, rows):
        return [r for t, r in rows if t == str(s.tenant_id)]

    def add_downtime(self, s, machine_id, start, minutes=10, code=None, text=None):
        self.downtime.append((str(s.tenant_id), real.FaultEvent(uuid4(), machine_id, start,
                                                                start + timedelta(minutes=minutes), code, text)))

    def add_incident(self, s, machine_id, title, started_at, fault_code=None):
        i = real.IncidentRef(uuid4(), machine_id, title, "open", fault_code, started_at)
        self.incidents.append((str(s.tenant_id), i))
        return i

    def add_problem_report(self, s):
        rid = uuid4()
        self.problem_reports.add((str(s.tenant_id), rid))
        return rid

    # -- versions --
    def record_version(self, s, machine_id, *, sha256, document_id=None, filename=None, controller_name=None,
                       source="upload", note=None, counts=None, imported_at=None):
        if source not in real.SOURCES:
            raise StoreInvalidInput("bad source")
        if not real._SHA256.match((sha256 or "").lower()):
            raise StoreInvalidInput("bad sha256")
        self.db.get(s, "machine", machine_id)
        for v in self._mine(s, self.versions):
            if v.machine_id == machine_id and v.sha256 == sha256.lower():
                return real.RecordResult(v, False, self.previous_version(s, v))
        now = imported_at or _now()
        v = real.PlcVersion(uuid4(), machine_id, document_id, sha256.lower(), filename, controller_name, source,
                            note, dict(counts or {}), UUID(str(s.user_id)), now, _now())
        self.versions.append((str(s.tenant_id), v))
        return real.RecordResult(v, True, self.previous_version(s, v))

    def get_version(self, s, version_id):
        for v in self._mine(s, self.versions):
            if v.id == version_id:
                return v
        raise store.StoreNotFound("plc version not found")

    def _sorted(self, s, machine_ids):
        return sorted((v for v in self._mine(s, self.versions) if v.machine_id in machine_ids),
                      key=lambda v: (v.imported_at, str(v.id)))

    def list_versions(self, s, machine_id, *, cursor=None, limit=None):
        self.db.get(s, "machine", machine_id)
        return self.db.page(list(reversed(self._sorted(s, {machine_id}))), cursor, limit)

    def all_versions(self, s, machine_ids, *, limit=500):
        return self._sorted(s, set(machine_ids))[:limit]

    def previous_version(self, s, v):
        vs = self._sorted(s, {v.machine_id})
        earlier = [x for x in vs if (x.imported_at, str(x.id)) < (v.imported_at, str(v.id))]
        return earlier[-1] if earlier else None

    def set_note(self, s, version_id, note):
        v = self.get_version(s, version_id)
        new = real.PlcVersion(**{**v.__dict__, "note": (note or "").strip() or None})
        self.versions = [(t, new if x.id == v.id else x) for t, x in self.versions]
        return new

    # -- changes --
    def save_change(self, s, a_id, b_id, summary):
        if a_id == b_id:
            raise StoreInvalidInput("two different versions")
        a, b = self.get_version(s, a_id), self.get_version(s, b_id)
        if a.machine_id != b.machine_id:
            raise StoreInvalidInput("same machine")
        old = self.find_change(s, a_id, b_id)
        c = real.PlcChange(old.id if old else uuid4(), a.machine_id, a_id, b_id, dict(summary),
                           old.created_at if old else _now())
        self.changes = [(t, x) for t, x in self.changes if x.id != c.id] + [(str(s.tenant_id), c)]
        return c

    def get_change(self, s, change_id):
        for c in self._mine(s, self.changes):
            if c.id == change_id:
                return c
        raise store.StoreNotFound("plc change not found")

    def find_change(self, s, a_id, b_id):
        return next((c for c in self._mine(s, self.changes) if (c.from_version_id, c.to_version_id) == (a_id, b_id)),
                    None)

    def list_changes(self, s, machine_ids, *, limit=500):
        return [c for c in self._mine(s, self.changes) if c.machine_id in set(machine_ids)][:limit]

    # -- links --
    def attach(self, s, change_id, *, incident_id=None, problem_report_id=None, note=None):
        if (incident_id is None) == (problem_report_id is None):
            raise StoreInvalidInput("exactly one target")
        self.get_change(s, change_id)
        if incident_id is not None and not any(i.id == incident_id for i in self._mine(s, self.incidents)):
            raise store.StoreNotFound("incident not found")
        if problem_report_id is not None and (str(s.tenant_id), problem_report_id) not in self.problem_reports:
            raise store.StoreNotFound("problem report not found")
        for x in self._mine(s, self.links):
            if x.change_id == change_id and (x.incident_id, x.problem_report_id) == (incident_id, problem_report_id):
                return x, False
        link = real.ChangeLink(uuid4(), change_id, incident_id, problem_report_id, note, UUID(str(s.user_id)), _now())
        self.links.append((str(s.tenant_id), link))
        return link, True

    def list_links(self, s, change_id):
        return [x for x in self._mine(s, self.links) if x.change_id == change_id]

    # -- timeline facts --
    def get_machine(self, s, machine_id):
        m = self.db.get(s, "machine", machine_id)
        return real.MachineRef(m.id, m.name, m.line_id)

    def line_machines(self, s, line_id) -> builtins.list:
        self.db.get(s, "line", line_id)
        return [real.MachineRef(m.id, m.name, m.line_id) for m in self.db.visible(s, "machine", line_id=line_id)]

    def fault_events(self, s, machine_ids, start, end, *, limit=5000):
        return sorted((e for e in self._mine(s, self.downtime) if e.machine_id in set(machine_ids)
                       and start <= e.started_at < end), key=lambda e: e.started_at)[:limit]

    def incidents_between(self, s, machine_ids, start, end, *, limit=500):
        return [i for i in self._mine(s, self.incidents) if i.machine_id in set(machine_ids)
                and start <= i.started_at < end][:limit]


@dataclass
class Installed:
    repo: FakePlcVersions
    documents: FakeDocuments
    incidents: FakeIncidents
    files: dict[str, bytes]


def install_fake_plc_versions(monkeypatch, db) -> Installed:
    """Patch store.plc_versions / documents / incidents with fakes. Returns them plus the file store dict."""
    repo, docs, incs = FakePlcVersions(db), FakeDocuments(), FakeIncidents()
    monkeypatch.setattr(store, "plc_versions", repo, raising=False)
    monkeypatch.setattr(store, "documents", docs)
    monkeypatch.setattr(store, "incidents", incs, raising=False)
    return Installed(repo, docs, incs, {})


def file_store(files: dict[str, bytes]):
    """(writer, reader) dependency overrides keeping file bytes in ``files``."""
    def writer(data: bytes, filename: str, tenant: str) -> str:
        ref = f"{uuid4().hex}.l5x"
        files[f"{tenant}/{ref}"] = data
        return ref

    def reader(principal, doc) -> bytes:
        return files[f"{principal.tenant_id}/{doc.storage_ref}"]
    return writer, reader


__all__ = ["FakeDocuments", "FakeIncidents", "FakePlcVersions", "Installed", "file_store",
           "install_fake_plc_versions"]

