"""In-memory stand-in for ``store.pipeline`` (brief 142). Reuses the store's pure rules (``clean``, ``stage_of``,
``counts``, ``deck_lines``, ``due``, CSV) so the fake cannot drift on them; packages/store/tests/test_pipeline_db.py
covers the real SQL and joins.

Linked records live in ``lois`` / ``plans`` / ``studies`` (dicts of ``LinkFacts`` fields): a test changes them the way
briefs 135, 116 and 136 would, and the next read shows the new stage.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from store import pipeline as real
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.pagination import Page


class FakePipeline:
    ALL_STAGES, CSV_COLUMNS, DUE_DAYS, HAND_STAGES = real.ALL_STAGES, real.CSV_COLUMNS, real.DUE_DAYS, real.HAND_STAGES
    KINDS, KIND_LABEL, STAGE_LABEL = real.KINDS, real.KIND_LABEL, real.STAGE_LABEL
    ProspectIn = real.ProspectIn
    clean = staticmethod(real.clean)
    stage_of = staticmethod(real.stage_of)
    counts = staticmethod(real.counts)
    deck_lines = staticmethod(real.deck_lines)
    due = staticmethod(real.due)
    to_csv = staticmethod(real.to_csv)
    parse_csv = staticmethod(real.parse_csv)

    def __init__(self, now: datetime):
        self.now = now
        self.rows: dict[UUID, real.Prospect] = {}
        self.lois: dict[UUID, dict] = {}
        self.plans: dict[UUID, dict] = {}
        self.studies: dict[UUID, dict] = {}

    @contextmanager
    def session(self):
        yield object()

    def sync(self) -> None:
        """Hook: refresh ``lois`` / ``plans`` / ``studies`` from another fake before a read (see tests/e2e)."""

    # ---- reads ----
    def _links(self, p: real.Prospect) -> real.LinkFacts:
        self.sync()
        lk = p.links
        f: dict = {}
        if lk.loi_id and lk.loi_id in self.lois:
            f.update(loi_id=lk.loi_id, **self.lois[lk.loi_id])
        if lk.plan_id and lk.plan_id in self.plans:
            f.update(plan_id=lk.plan_id, **self.plans[lk.plan_id])
        sid = lk.case_study_id
        from_plan = False
        if sid is None and lk.plan_id:
            found = [k for k, v in self.studies.items() if v.get("plan_id") == lk.plan_id
                     and v["case_study_status"] != "withdrawn"]
            sid, from_plan = (found[-1], True) if found else (None, False)
        if sid and sid in self.studies:
            f.update(case_study_id=sid, case_study_from_plan=from_plan,
                     **{k: v for k, v in self.studies[sid].items() if k != "plan_id"})
        return real.LinkFacts(**f)

    def _view(self, p: real.Prospect) -> real.Prospect:
        return replace(p, links=self._links(p))

    def get(self, s, prospect_id):
        if prospect_id not in self.rows:
            raise StoreNotFound(f"prospect {prospect_id} not found")
        return self._view(self.rows[prospect_id])

    def list_all(self, s, *, limit=real.MAX_PROSPECTS):
        return [self._view(p) for _, p in sorted(self.rows.items())][:limit]

    def list_prospects(self, s, *, cursor=None, limit=None):
        items = self.list_all(s)
        start, n = int(cursor or 0), limit or 50
        nxt = str(start + n) if start + n < len(items) else None
        return Page(items=items[start:start + n], next_cursor=nxt)

    # ---- writes ----
    def _put(self, p: real.Prospect) -> real.Prospect:
        self.rows[p.id] = replace(p, updated_at=self.now)
        return self.get(None, p.id)

    def _new(self, c: real.ProspectIn, *, stage="contacted", conversation_on=None, not_now_reason=None, today=None,
             created_by=None) -> real.Prospect:
        return self._put(real.Prospect(
            id=real.uuid7(), organisation=c.organisation, kind=c.kind, person_name=c.person_name,
            person_role=c.person_role, city=c.city, state=c.state, source=c.source, notes=c.notes, hand_stage=stage,
            conversation_on=conversation_on, not_now_reason=not_now_reason,
            not_now_on=today if not_now_reason else None, next_action=c.next_action,
            next_action_on=c.next_action_on, links=real.LinkFacts(), created_by=created_by, created_at=self.now,
            updated_at=self.now))

    def create(self, s, x, *, today, created_by=None):
        return self._new(real.clean(x), today=today, created_by=created_by)

    def update(self, s, prospect_id, x):
        c = real.clean(x)
        cur = self.rows[self.get(s, prospect_id).id]
        return self._put(replace(cur, organisation=c.organisation, kind=c.kind, person_name=c.person_name,
                                 person_role=c.person_role, city=c.city, state=c.state, source=c.source, notes=c.notes,
                                 next_action=c.next_action, next_action_on=c.next_action_on))

    def delete(self, s, prospect_id):
        self.get(s, prospect_id)
        del self.rows[prospect_id]

    def set_stage(self, s, prospect_id, to, *, on):
        if to not in real.HAND_STAGES:
            raise StoreInvalidTransition("set by its record")
        cur = self.rows[self.get(s, prospect_id).id]
        conv = None if to == "contacted" else (cur.conversation_on or on)
        return self._put(replace(cur, hand_stage=to, conversation_on=conv))

    def park(self, s, prospect_id, reason, *, on):
        if not (reason or "").strip():
            raise StoreInvalidInput("reason is required")
        cur = self.rows[self.get(s, prospect_id).id]
        return self._put(replace(cur, not_now_reason=reason.strip(), not_now_on=on))

    def unpark(self, s, prospect_id):
        cur = self.rows[self.get(s, prospect_id).id]
        return self._put(replace(cur, not_now_reason=None, not_now_on=None))

    def link(self, s, prospect_id, **given):
        self.sync()
        cur = self.rows[self.get(s, prospect_id).id]
        known = {"loi_id": self.lois, "plan_id": self.plans, "case_study_id": self.studies}
        lk = cur.links
        for col, v in given.items():
            if v is not None:
                if v not in known[col]:
                    raise StoreNotFound(f"{col} {v} not found")
                if any(getattr(p.links, col) == v for k, p in self.rows.items() if k != prospect_id):
                    raise StoreInvalidTransition("that record is already linked to another prospect")
            lk = replace(lk, **{col: v})
        return self._put(replace(cur, links=lk))

    def import_rows(self, s, got, *, today, created_by=None):
        seen = {(p.organisation.lower(), (p.person_name or "").lower()) for p in self.rows.values()}
        created, skipped, notes = [], [], []
        for r in got:
            key = (r.prospect.organisation.lower(), (r.prospect.person_name or "").lower())
            if key in seen:
                skipped.append((r.line, "already in the pipeline (same organisation and person)"))
                continue
            seen.add(key)
            created.append(self._new(real.clean(r.prospect), stage=r.stage, conversation_on=r.conversation_on,
                                     not_now_reason=r.not_now_reason, today=today, created_by=created_by))
            if r.note:
                notes.append((r.line, r.note))
        return real.ImportResult(created=created, skipped=skipped, notes=notes)

    def link_options(self, s, *, limit=200):
        self.sync()
        held = {getattr(p.links, c): p.id for p in self.rows.values() for c in ("loi_id", "plan_id", "case_study_id")
                if getattr(p.links, c)}

        def opts(d, label_key, status_key):
            return [real.LinkOption(id=k, label=v.get(label_key) or str(k), status=v.get(status_key) or "",
                                    linked_to=held.get(k)) for k, v in d.items()]
        return real.LinkOptions(lois=opts(self.lois, "loi_label", "loi_status"),
                                plans=opts(self.plans, "plan_label", "plan_status"),
                                case_studies=opts(self.studies, "case_study_label", "case_study_status"))
