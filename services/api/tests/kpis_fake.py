"""In-memory stand-in for store.kpis (uses the real parser matcher). Shared by route and e2e tests."""
from __future__ import annotations

from types import SimpleNamespace

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

import store
from parser.mes import LineRef, MachineRef, MesMatcher, import_mes
from store.known_names import waits


@dataclass(frozen=True)
class FakeImport:
    id: UUID
    tenant: str
    filename: str
    kind: str
    file_type: str
    total_rows: int
    imported_rows: int
    rejected_rows: int
    matched_rows: int
    rejected: list
    unmatched: list
    column_map: dict
    created_at: datetime | None = None
    waiting_rows: int = 0


@dataclass(frozen=True)
class FakeRun:
    id: UUID
    tenant: str
    line_id: UUID | None
    machine_id: UUID | None
    line_ref: str | None
    machine_ref: str | None
    shift: str | None
    started_at: datetime
    ended_at: datetime
    good: int
    scrap: int
    ideal_cycle_seconds: float
    source_file: str
    source_row: int


@dataclass(frozen=True)
class FakeEvent:
    id: UUID
    tenant: str
    line_id: UUID | None
    machine_id: UUID | None
    machine_name: str | None
    line_ref: str | None
    machine_ref: str | None
    started_at: datetime
    ended_at: datetime
    reason_code: str | None
    reason_text: str | None
    planned: bool
    source_file: str
    source_row: int
    match_method: str | None
    oee_loss: bool | None = None


def _uuid(v):
    return UUID(str(v)) if v else None


class FakeKpis:
    def __init__(self, db):
        self.db = db
        self.imports: list[FakeImport] = []
        self.runs: list[FakeRun] = []
        self.events: list[FakeEvent] = []
        self.gap_source = None                  # FakeConnections sets this: its line_gaps (brief 336)
        self.unread_source = None               # and its unread_now (brief 345)
        self.machines_source = None             # and its unread_machines (brief 358)

    def unread_rows(self, s, line_id, start, end, machine_id=None):
        return []                                # parts made while not read (brief 383): tested on real Postgres

    def unread_now(self, s, line_id):
        return self.unread_source(s, line_id) if self.unread_source else []

    def unread_machines(self, s, line_id, start, end):
        return self.machines_source(s, line_id, start, end) if self.machines_source else []

    def line_gaps(self, s, line_id, start, end):
        return self.gap_source(s, line_id, start, end) if self.gap_source else []

    def save_import(self, s, filename, result):
        ms = self.db.visible(s, "machine")
        names = {str(m.id): m.name for m in ms}
        matcher = MesMatcher(
            [MachineRef(str(m.id), m.name, m.data.get("external_id"), str(m.line_id)) for m in ms],
            [LineRef(str(ln.id), ln.name) for ln in self.db.visible(s, "line")])
        imp_id, matched, waiting, unmatched = uuid4(), 0, 0, []
        with_machines = {str(m.line_id) for m in ms}
        for item in (result.events if result.kind == "downtime" else result.runs):
            m = matcher.match(item.machine_ref, item.line_ref)
            hit = m.machine_id is not None or (m.matched and not item.machine_ref)
            asks = waits(item.machine_ref, m.machine_id, m.line_id, set(), with_machines)
            matched += hit
            waiting += asks
            if not hit:
                unmatched.append({"row": item.source_row, "machine_ref": item.machine_ref,
                                  "line_ref": item.line_ref, "reason": m.reason, "waiting": asks})
            common = dict(id=uuid4(), tenant=s.tenant_id, line_id=_uuid(m.line_id), machine_id=_uuid(m.machine_id),
                          line_ref=item.line_ref, machine_ref=item.machine_ref, started_at=item.start,
                          ended_at=item.end, source_file=filename, source_row=item.source_row)
            if result.kind == "downtime":
                self.events = [e for e in self.events if not (
                    e.tenant == s.tenant_id and (e.machine_ref, e.line_ref, e.started_at) ==
                    (item.machine_ref, item.line_ref, item.start))]
                self.events.append(FakeEvent(
                    **common, machine_name=names.get(m.machine_id or ""), reason_code=item.reason_code,
                    reason_text=item.reason_text, planned=item.planned, match_method=m.method))
            else:
                self.runs = [r for r in self.runs if not (
                    r.tenant == s.tenant_id and (r.line_ref, r.machine_ref, r.started_at) ==
                    (item.line_ref, item.machine_ref, item.start))]
                self.runs.append(FakeRun(**common, shift=item.shift, good=item.good, scrap=item.scrap,
                                         ideal_cycle_seconds=item.ideal_cycle_seconds))
        imp = FakeImport(imp_id, s.tenant_id, filename, result.kind, result.file_type, result.total_rows,
                         result.valid_rows, len(result.rejected), matched,
                         [{"row": r.row_number, "reason": r.reason} for r in result.rejected], unmatched,
                         result.column_map, waiting_rows=waiting)
        self.imports.append(imp)
        return imp

    def import_file(self, s, data, filename, *, kind=None, column_map=None, day_first=None):
        return self.save_import(s, filename, import_mes(data, kind=kind, column_map=column_map, day_first=day_first))

    def get_import(self, s, import_id):
        for i in self.imports:
            if i.tenant == s.tenant_id and i.id == import_id:
                return i
        raise store.StoreNotFound(f"MES import {import_id} not found")

    def _line(self, s, line_id):
        self.db.get(s, "line", line_id)  # StoreNotFound across tenants, like require_visible

    def runs_for_line(self, s, line_id, start, end, *, export_only=False):
        self._line(s, line_id)
        return sorted((r for r in self.runs if r.tenant == s.tenant_id and r.line_id == line_id
                       and start <= r.started_at < end), key=lambda r: r.started_at)

    period_rows = runs_for_line    # brief 327: the same rows with fewer columns

    def run_starts(self, s, line_id, start, end):
        return [SimpleNamespace(id=r.id, started_at=r.started_at, shift=r.shift, runs=1)
                for r in self.runs_for_line(s, line_id, start, end)]

    def events_for_line(self, s, line_id, start, end, *, export_only=False):
        self._line(s, line_id)
        return sorted((e for e in self.events if e.tenant == s.tenant_id and e.line_id == line_id
                       and e.ended_at > start and e.started_at < end), key=lambda e: e.started_at)

    def runs_between(self, s, start, end):
        return sorted((r for r in self.runs if r.tenant == s.tenant_id and r.line_id is not None
                       and start <= r.started_at < end), key=lambda r: r.started_at)

    def events_between(self, s, start, end):
        return sorted((e for e in self.events if e.tenant == s.tenant_id and e.line_id is not None
                       and e.ended_at > start and e.started_at < end), key=lambda e: e.started_at)

    def all_lines(self, s, limit=500):
        from types import SimpleNamespace

        return [SimpleNamespace(id=r.id) for r in self.db.visible(s, "line")][:limit]

    def line_names(self, s, ids):
        return {r.id: r.name for r in self.db.visible(s, "line") if r.id in set(ids)}

    def machine_names(self, s, ids):
        return {r.id: r.name for r in self.db.visible(s, "machine") if r.id in set(ids)}


class FakeRiskScores:
    """Only `latest`, which the KPI route reads to show a top loss machine's saved risk score."""

    def __init__(self, scores=None):
        self.scores = dict(scores or {})

    def latest_scores(self, s, machine_ids):
        return {m: self.scores[m] for m in machine_ids if self.scores.get(m) is not None}

    def latest(self, s, machine_id):
        score = self.scores.get(machine_id)
        if score is None:
            return None
        return type("SavedRisk", (), {"score": score, "computed_at": datetime(2026, 12, 1)})()
