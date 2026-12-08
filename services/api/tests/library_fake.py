"""In-memory stand-in for store.library (same rules, transitions and errors). Shared by route and e2e tests.
The real repository is covered against Postgres in packages/store/tests/test_library_db.py."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

from store import library as real
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.pagination import Page


def _now():
    return datetime.now(timezone.utc)


def _uid(s):
    return UUID(s.user_id) if s.user_id else None


class FakeLibrary:
    ItemIn = real.ItemIn
    RevisionIn = real.RevisionIn
    SuggestionIn = real.SuggestionIn
    FmeaIn = real.FmeaIn
    FmeaRowIn = real.FmeaRowIn
    DoeIn = real.DoeIn
    SECTIONS = real.SECTIONS

    def __init__(self, db):
        self.db = db
        self.items: dict[UUID, tuple[str, dict]] = {}
        self.revs: dict[UUID, tuple[str, real.Revision]] = {}
        self.notes: list[tuple[str, real.Note]] = []
        self.sugs: dict[UUID, tuple[str, real.Suggestion]] = {}
        self.fmeas: dict[UUID, tuple[str, dict]] = {}
        self.studies: dict[UUID, tuple[str, real.DoeStudy]] = {}
        self.sources: dict[str, list[real.KnowledgeSource]] = {}

    # ---- helpers ----
    def _mine(self, table, s, id_, what):
        got = table.get(id_ if isinstance(id_, UUID) else UUID(str(id_)))
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound(f"{what} {id_} not found")
        return got[1]

    def _machine_on_line(self, s, machine_id, line_id):
        if machine_id is None:
            return None
        m = self.db.get(s, "machine", machine_id)
        if str(m.line_id) != str(line_id):
            raise StoreInvalidInput("the machine is not on this line")
        return m

    def _item(self, s, d):
        revs = [r for t, r in self.revs.values() if t == s.tenant_id and r.item_id == d["id"]]
        revs.sort(key=lambda r: r.created_at)
        cur = next((r for r in revs if r.id == d["current_revision_id"]), None)
        latest = revs[-1] if revs else None
        line = self.db.get(s, "line", d["line_id"])
        m = self.db.get(s, "machine", d["machine_id"]) if d["machine_id"] else None
        return real.Item(id=d["id"], scope="machine" if d["machine_id"] else "line",
                         scope_id=d["machine_id"] or d["line_id"], line_id=d["line_id"], line_name=line.name,
                         machine_id=d["machine_id"], machine_name=m.name if m else None, kind=d["kind"],
                         title=d["title"], description=d["description"], tags=list(d["tags"]),
                         rev_scheme=d["rev_scheme"], cad_part_id=d["cad_part_id"],
                         current_revision_id=d["current_revision_id"], current_label=cur.label if cur else None,
                         latest_revision_id=latest.id if latest else None, latest_label=latest.label if latest else None,
                         latest_status=latest.status if latest else None, revision_count=len(revs),
                         created_by=d["created_by"], created_at=d["created_at"], updated_at=d["created_at"])

    @staticmethod
    def _tags(v):
        out = []
        for t in v or ():
            t = " ".join(str(t).split()).lower()[:40]
            if t and t not in out:
                out.append(t)
        return out

    # ---- items ----
    def create_item(self, s, p):
        if p.kind not in real.KINDS:
            raise StoreInvalidInput("unknown kind")
        title = " ".join((p.title or "").split())
        if not title:
            raise StoreInvalidInput("title is required")
        self.db.get(s, "line", p.line_id)
        self._machine_on_line(s, p.machine_id, p.line_id)
        d = {"id": uuid4(), "line_id": p.line_id, "machine_id": p.machine_id, "kind": p.kind, "title": title,
             "description": p.description, "tags": self._tags(p.tags), "rev_scheme": p.rev_scheme,
             "cad_part_id": p.cad_part_id, "current_revision_id": None, "created_by": _uid(s), "created_at": _now()}
        self.items[d["id"]] = (s.tenant_id, d)
        return self._item(s, d)

    def get_item(self, s, item_id):
        return self._item(s, self._mine(self.items, s, item_id, "library item"))

    def update_item(self, s, item_id, *, title=None, kind=None, tags=None, description=real._UNSET,
                    machine_id=real._UNSET):
        d = self._mine(self.items, s, item_id, "library item")
        if kind is not None and kind not in real.KINDS:
            raise StoreInvalidInput("unknown kind")
        if machine_id is not real._UNSET:
            self._machine_on_line(s, machine_id, d["line_id"])
            d["machine_id"] = machine_id
        if title is not None:
            d["title"] = title.strip()
        if kind is not None:
            d["kind"] = kind
        if tags is not None:
            d["tags"] = self._tags(tags)
        if description is not real._UNSET:
            d["description"] = description
        return self._item(s, d)

    def _line_items(self, s, line_id):
        return [d for t, d in self.items.values() if t == s.tenant_id and str(d["line_id"]) == str(line_id)]

    def list_items(self, s, line_id, *, kind=None, machine_id=None, q=None, tag=None, cursor=None, limit=None):
        out = []
        kinds = [kind] if isinstance(kind, str) else kind
        for d in self._line_items(s, line_id):
            if kinds and d["kind"] not in kinds:
                continue
            if machine_id and d["machine_id"] != machine_id:
                continue
            if q and q.lower() not in (d["title"] + " " + " ".join(d["tags"])).lower():
                continue
            if tag and tag.lower() not in d["tags"]:
                continue
            out.append(self._item(s, d))
        return self.db.page(out, cursor, limit)

    def list_for_machine(self, s, machine_id):
        return [self._item(s, d) for t, d in self.items.values() if t == s.tenant_id and d["machine_id"] == machine_id]

    def find_by_cad_part(self, s, cad_part_id):
        for t, d in self.items.values():
            if t == s.tenant_id and d["cad_part_id"] == cad_part_id:
                return self._item(s, d)
        return None

    # ---- revisions ----
    def add_revision(self, s, item_id, r):
        it = self.get_item(s, item_id)
        if not r.file_ref and r.body is None:
            raise StoreInvalidInput("a revision needs a file or a body")
        if it.revision_count and not (r.change_note or "").strip():
            raise StoreInvalidInput("change note is required")
        revs = self.list_revisions(s, item_id)
        label = r.label or real.next_label(it.rev_scheme, revs[-1].label if revs else None)
        if any(x.label == label for x in revs):
            raise StoreInvalidInput(f"revision {label} already exists")
        for x in revs:
            if x.status == "draft":
                self.revs[x.id] = (s.tenant_id, replace(x, status="superseded", superseded_at=_now()))
        rev = real.Revision(id=uuid4(), item_id=it.id, label=label, file_ref=r.file_ref, filename=r.filename,
                            media_type=r.media_type, size_bytes=r.size_bytes, sha256=r.sha256, body=r.body,
                            change_note=(r.change_note or None) and r.change_note.strip(), status="draft",
                            approver_name=None, released_by=None, released_at=None, superseded_at=None,
                            created_by=_uid(s), created_at=_now())
        self.revs[rev.id] = (s.tenant_id, rev)
        return rev

    def get_revision(self, s, revision_id):
        return self._mine(self.revs, s, revision_id, "revision")

    def list_revisions(self, s, item_id):
        self.get_item(s, item_id)
        return sorted((r for t, r in self.revs.values() if t == s.tenant_id and r.item_id == item_id),
                      key=lambda r: r.created_at)

    def release_revision(self, s, revision_id, *, approver_name):
        cur = self.get_revision(s, revision_id)
        if not (approver_name or "").strip():
            raise StoreInvalidInput("approver name is required")
        if cur.status != "draft":
            raise StoreInvalidTransition(f"revision {cur.label} is {cur.status}")
        for x in self.list_revisions(s, cur.item_id):
            if x.status == "released":
                self.revs[x.id] = (s.tenant_id, replace(x, status="superseded", superseded_at=_now()))
        rel = replace(cur, status="released", approver_name=approver_name.strip(), released_by=_uid(s),
                      released_at=_now())
        self.revs[rel.id] = (s.tenant_id, rel)
        self._mine(self.items, s, cur.item_id, "library item")["current_revision_id"] = rel.id
        return rel

    def line_export(self, s, line_id):
        self.db.get(s, "line", line_id)
        return [(self._item(s, d), self.list_revisions(s, d["id"])) for d in self._line_items(s, line_id)]

    # ---- knowledge ----
    def _notes(self, s, machine_id, section):
        return sorted((n for t, n in self.notes if t == s.tenant_id and n.machine_id == machine_id
                       and n.section == section), key=lambda n: n.version)

    def knowledge(self, s, machine_id):
        self.db.get(s, "machine", machine_id)
        out = []
        for sec in real.SECTIONS:
            ns = self._notes(s, machine_id, sec)
            out.append(ns[-1] if ns else real.Note(machine_id, sec, "", 0, None, None, None, None, None))
        return out

    def save_section(self, s, machine_id, section, body, *, base_version, note=None, suggestion_id=None,
                     restored_from=None):
        if section not in real.SECTIONS:
            raise StoreInvalidInput("unknown section")
        self.db.get(s, "machine", machine_id)
        ns = self._notes(s, machine_id, section)
        have = ns[-1].version if ns else 0
        if base_version != have:
            raise StoreInvalidTransition("someone saved this section since you opened it")
        n = real.Note(machine_id, section, (body or "").strip("\n"), have + 1, note, restored_from, suggestion_id,
                      _uid(s), _now())
        self.notes.append((s.tenant_id, n))
        return n

    def section_history(self, s, machine_id, section):
        return list(reversed(self._notes(s, machine_id, section)))

    def restore_section(self, s, machine_id, section, version):
        ns = self._notes(s, machine_id, section)
        old = next((n for n in ns if n.version == version), None)
        if old is None:
            raise StoreNotFound(f"version {version} not found")
        return self.save_section(s, machine_id, section, old.body, base_version=ns[-1].version,
                                 note=f"Restored version {version}", restored_from=version)

    def add_sources(self, machine_id, sources):
        self.sources.setdefault(str(machine_id), []).extend(sources)

    def knowledge_sources(self, s, machine_id, *, since):
        self.db.get(s, "machine", machine_id)
        return [x for x in self.sources.get(str(machine_id), []) if x.at is None or x.at >= since]

    def known_source_keys(self, s, machine_id):
        return {x.source_key for t, x in self.sugs.values() if t == s.tenant_id and x.machine_id == machine_id}

    def add_suggestions(self, s, items):
        out = []
        for p in items:
            if p.source_key in self.known_source_keys(s, p.machine_id):
                continue
            x = real.Suggestion(id=uuid4(), machine_id=p.machine_id, section=p.section, text=p.text,
                                cites=list(p.cites), status="proposed", accepted_text=None, model=p.model,
                                source_key=p.source_key, decided_by=None, decided_at=None, created_at=_now())
            self.sugs[x.id] = (s.tenant_id, x)
            out.append(x)
        return out

    def list_suggestions(self, s, machine_id, *, status="proposed"):
        return [x for t, x in self.sugs.values() if t == s.tenant_id and x.machine_id == machine_id
                and (status is None or x.status == status)]

    def decide_suggestion(self, s, suggestion_id, decision, text=None):
        cur = self._mine(self.sugs, s, suggestion_id, "suggestion")
        if cur.status != "proposed":
            raise StoreInvalidTransition(f"this suggestion was already {cur.status}")
        note = None
        kept = None
        if decision == "accept":
            kept = " ".join((text if text is not None else cur.text).split())
            ns = self._notes(s, cur.machine_id, cur.section)
            body = (ns[-1].body.rstrip() + "\n" if ns and ns[-1].body.strip() else "") + f"- {kept}"
            note = self.save_section(s, cur.machine_id, cur.section, body, base_version=ns[-1].version if ns else 0,
                                     note="Accepted AI suggestion", suggestion_id=cur.id)
        new = replace(cur, status="accepted" if decision == "accept" else "rejected", accepted_text=kept,
                      decided_by=_uid(s), decided_at=_now())
        self.sugs[new.id] = (s.tenant_id, new)
        return new, note

    # ---- FMEA ----
    def _fmea(self, s, d):
        m = self.db.get(s, "machine", d["machine_id"]) if d["machine_id"] else None
        return real.Fmea(id=d["id"], family_id=d["family_id"], line_id=d["line_id"], machine_id=d["machine_id"],
                         machine_name=m.name if m else None, type=d["type"], title=d["title"], revision=d["revision"],
                         status=d["status"], change_note=d["change_note"], approver_name=d["approver_name"],
                         released_by=d["released_by"], released_at=d["released_at"], created_at=d["created_at"],
                         updated_at=d["created_at"], row_count=len(d["rows"]), rows=list(d["rows"]))

    @staticmethod
    def _rows(items):
        return [real.FmeaRowRec(id=uuid4(), position=i, data=x.data, severity=x.severity, occurrence=x.occurrence,
                                detection=x.detection, rpn=x.rpn, ap=x.ap, source_pfmea_item_id=x.source_pfmea_item_id)
                for i, x in enumerate(items)]

    def create_fmea(self, s, p, items=()):
        if p.type not in real.FMEA_TYPES:
            raise StoreInvalidInput("bad type")
        self.db.get(s, "line", p.line_id)
        self._machine_on_line(s, p.machine_id, p.line_id)
        fid = uuid4()
        d = {"id": fid, "family_id": fid, "line_id": p.line_id, "machine_id": p.machine_id, "type": p.type,
             "title": p.title.strip(), "revision": p.revision, "status": "draft", "change_note": None,
             "approver_name": None, "released_by": None, "released_at": None, "created_at": _now(),
             "rows": self._rows(items)}
        self.fmeas[fid] = (s.tenant_id, d)
        return self._fmea(s, d)

    def get_fmea(self, s, fmea_id):
        return self._fmea(s, self._mine(self.fmeas, s, fmea_id, "FMEA"))

    def list_fmeas(self, s, line_id, *, type=None, cursor=None, limit=None):  # noqa: A002
        out = [self._fmea(s, d) for t, d in self.fmeas.values() if t == s.tenant_id
               and str(d["line_id"]) == str(line_id) and (type is None or d["type"] == type)]
        return self.db.page(out, cursor, limit)

    def replace_rows(self, s, fmea_id, items, *, title=None):
        d = self._mine(self.fmeas, s, fmea_id, "FMEA")
        if d["status"] != "draft":
            raise StoreInvalidTransition(f"revision {d['revision']} is {d['status']}")
        d["rows"] = self._rows(items)
        if title is not None:
            d["title"] = title
        return self._fmea(s, d)

    def fmea_family(self, s, fmea_id):
        d = self._mine(self.fmeas, s, fmea_id, "FMEA")
        return sorted((self._fmea(s, x) for t, x in self.fmeas.values() if t == s.tenant_id
                       and x["family_id"] == d["family_id"]), key=lambda f: f.created_at)

    def new_fmea_revision(self, s, fmea_id, *, change_note):
        fam = self.fmea_family(s, fmea_id)
        if any(f.status == "draft" for f in fam):
            raise StoreInvalidTransition("a draft revision of this FMEA is already open")
        last = self._mine(self.fmeas, s, fam[-1].id, "FMEA")
        nid = uuid4()
        d = dict(last, id=nid, revision=real.next_label("letter", last["revision"]), status="draft",
                 change_note=change_note, approver_name=None, released_by=None, released_at=None, created_at=_now(),
                 rows=[replace(r, id=uuid4()) for r in last["rows"]])
        self.fmeas[nid] = (s.tenant_id, d)
        return self._fmea(s, d)

    def release_fmea(self, s, fmea_id, *, approver_name):
        d = self._mine(self.fmeas, s, fmea_id, "FMEA")
        if not (approver_name or "").strip():
            raise StoreInvalidInput("approver name is required")
        if d["status"] != "draft":
            raise StoreInvalidTransition(f"revision {d['revision']} is {d['status']}")
        for t, x in self.fmeas.values():
            if t == s.tenant_id and x["family_id"] == d["family_id"] and x["status"] == "released":
                x["status"] = "superseded"
        d.update(status="released", approver_name=approver_name.strip(), released_by=_uid(s), released_at=_now())
        return self._fmea(s, d)

    # ---- DOE ----
    def create_study(self, s, p):
        self.db.get(s, "line", p.line_id)
        m = self._machine_on_line(s, p.machine_id, p.line_id)
        x = real.DoeStudy(id=uuid4(), line_id=p.line_id, machine_id=p.machine_id, machine_name=m.name if m else None,
                          title=p.title, objective=p.objective, factors=p.factors, responses=p.responses,
                          design=p.design, results={}, analysis=None, status="designed", created_by=_uid(s),
                          created_at=_now(), updated_at=_now())
        self.studies[x.id] = (s.tenant_id, x)
        return x

    def get_study(self, s, study_id):
        return self._mine(self.studies, s, study_id, "DOE study")

    def list_studies(self, s, line_id, *, cursor=None, limit=None):
        out = [x for t, x in self.studies.values() if t == s.tenant_id and str(x.line_id) == str(line_id)]
        return self.db.page(out, cursor, limit)

    def save_results(self, s, study_id, *, results, analysis, status):
        x = replace(self.get_study(s, study_id), results=results, analysis=analysis, status=status, updated_at=_now())
        self.studies[x.id] = (s.tenant_id, x)
        return x


class FakePfmea:
    """Brief 94's store.pm_plans, PFMEA part only: list_items."""

    def __init__(self):
        self.items: list = []

    def add(self, line_id, content, status="proposed", machine_name="Press", fault_code="E-7"):
        from types import SimpleNamespace

        x = SimpleNamespace(id=uuid4(), line_id=line_id, status=status, content=content, machine_name=machine_name,
                            fault_code=fault_code)
        self.items.append(x)
        return x

    def list_items(self, s, line_id, *, status=None, cursor=None, limit=None):
        return Page(items=[x for x in self.items if str(x.line_id) == str(line_id)], next_cursor=None)


class MemDocs:
    """jobqueue DocumentStore stand-in: bytes per (tenant, ref)."""

    def __init__(self):
        self.blobs: dict[tuple[str, str], bytes] = {}

    def put(self, ref, tenant, data):
        self.blobs[(str(tenant), ref)] = data

    def get(self, ref, tenant):
        try:
            return self.blobs[(str(tenant), ref)]
        except KeyError:
            raise FileNotFoundError(ref) from None
