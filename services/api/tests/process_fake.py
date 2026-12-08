"""In-memory stand-in for store.process_params, on top of v3_harness.FakeDB (per-tenant rows).

Reuses the real dataclasses and spec validation so routes see the same shapes and rules. The real
repository, retention SQL and RLS are covered by packages/store/tests/test_process_params_db.py.
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
from uuid import UUID

import store
import store.process_params as real
from parser.process import check_limits
from store.errors import StoreInvalidCursor, StoreInvalidInput, StoreNotFound


def _now():
    return datetime.now(timezone.utc)


class FakeProcessParams:
    EventIn = real.EventIn
    EvaluationIn = real.EvaluationIn
    MAX_ANALYSIS_SAMPLES = real.MAX_ANALYSIS_SAMPLES
    MAX_SAMPLES_PER_PARAMETER = real.MAX_SAMPLES_PER_PARAMETER

    def __init__(self, db):
        self.db = db
        self.params: dict[UUID, tuple[str, real.Parameter]] = {}
        self.samples: dict[UUID, dict[datetime, float]] = {}
        self.imports: dict[UUID, tuple[str, real.ProcessImportRecord]] = {}
        self.events: dict[UUID, list[tuple[str, real.Event]]] = {}

    # -- helpers --
    def _param(self, s, pid) -> real.Parameter:
        got = self.params.get(UUID(str(pid)))
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound(f"process parameter {pid} not found")
        return got[1]

    def _put(self, s, p: real.Parameter) -> real.Parameter:
        self.params[p.id] = (s.tenant_id, p)
        return p

    def _ensure(self, s, machine_id, name, unit) -> real.Parameter:
        for tenant, p in self.params.values():
            if tenant == s.tenant_id and str(p.machine_id) == str(machine_id) and p.name == name:
                if unit and not p.unit:
                    p = self._put(s, dataclasses.replace(p, unit=unit))
                return p
        p = real.Parameter(
            id=real.uuid7(), machine_id=UUID(str(machine_id)), name=name, unit=unit, target=None, lsl=None,
            usl=None, spec_source=None, spec_note=None, spec_updated_at=None, baseline_start=None,
            baseline_end=None, status="insufficient_data", flag_count=0, event_count=0, cpk=None, center=None,
            ucl=None, lcl=None, sample_count=0, first_ts=None, last_ts=None, last_value=None, evaluated_at=None,
            created_at=_now())
        return self._put(s, p)

    def _refresh(self, s, pid) -> None:
        data = self.samples.get(pid, {})
        keys = sorted(data)
        p = self._param(s, pid)
        self._put(s, dataclasses.replace(p, sample_count=len(keys), first_ts=keys[0] if keys else None,
                                         last_ts=keys[-1] if keys else None,
                                         last_value=data[keys[-1]] if keys else None))

    # -- repository --
    def save_import(self, s, machine_id, filename, result, *, max_samples=real.MAX_SAMPLES_PER_PARAMETER):
        self.db.get(s, "machine", machine_id)
        ids = []
        for series in result.parameters.values():
            p = self._ensure(s, machine_id, series.name, series.unit)
            ids.append(p.id)
            data = self.samples.setdefault(p.id, {})
            for smp in series.samples:
                data[smp.ts] = smp.value
            for ts in sorted(data)[:-max_samples]:
                del data[ts]
            self._refresh(s, p.id)
        rec = real.ProcessImportRecord(
            id=real.uuid7(), machine_id=UUID(str(machine_id)), filename=filename, layout=result.layout,
            total_rows=result.total_rows, imported_samples=result.sample_count, rejected_rows=len(result.rejected),
            rejected=[{"row": r.row_number, "column": r.column, "reason": r.reason} for r in result.rejected],
            parameters=list(result.parameters), parameter_ids=ids, created_at=_now())
        self.imports[rec.id] = (s.tenant_id, rec)
        return rec

    def get_import(self, s, import_id):
        got = self.imports.get(UUID(str(import_id)))
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound("process import not found")
        return got[1]

    def get_parameter(self, s, pid):
        return self._param(s, pid)

    def list_parameters(self, s, machine_id, cursor=None, limit=None):
        items = sorted((p for t, p in self.params.values()
                        if t == s.tenant_id and str(p.machine_id) == str(machine_id)), key=lambda p: p.id)
        return self.db.page(items, cursor, limit)

    def set_spec(self, s, pid, *, lsl, usl, target=None, unit=None, source="manual", note=None):
        p = self._param(s, pid)
        clearing = lsl is None and usl is None and target is None
        if not clearing:
            try:
                check_limits(lsl, usl, target)
            except ValueError as exc:
                raise StoreInvalidInput(str(exc), details={"field": "spec"}) from None
        return self._put(s, dataclasses.replace(
            p, lsl=lsl, usl=usl, target=target, unit=unit or p.unit, spec_source=None if clearing else source,
            spec_note=None if clearing else note, spec_updated_at=_now()))

    def apply_specs(self, s, machine_id, specs):
        self.db.get(s, "machine", machine_id)
        out = []
        for sp in specs:
            p = self._ensure(s, machine_id, sp.parameter, sp.unit)
            out.append(self.set_spec(s, p.id, lsl=sp.lsl, usl=sp.usl, target=sp.target, unit=sp.unit,
                                     source="csv", note=f"spec file row {sp.source_row}"))
        return out

    def set_baseline(self, s, pid, start, end):
        p = self._param(s, pid)
        if (start is None) != (end is None) or (start is not None and not start < end):
            raise StoreInvalidInput("bad baseline", details={"field": "baseline"})
        return self._put(s, dataclasses.replace(p, baseline_start=start, baseline_end=end))

    def load_samples(self, s, pid, *, start=None, end=None, limit=real.MAX_ANALYSIS_SAMPLES):
        try:
            self._param(s, pid)
        except StoreNotFound:
            return []
        data = self.samples.get(UUID(str(pid)), {})
        keys = [k for k in sorted(data) if (start is None or k >= start) and (end is None or k <= end)]
        return [(k, data[k]) for k in keys[-limit:]]

    def save_evaluation(self, s, pid, ev):
        if ev.status not in real.STATUSES:
            raise StoreInvalidInput("bad status", details={"field": "status"})
        p = self._param(s, pid)
        events = sorted(ev.events, key=lambda e: e.start_ts)[-real.MAX_EVENTS_PER_PARAMETER:]
        for e in events:
            if not e.citation.strip():
                raise StoreInvalidInput("every event cites its rule", details={"field": "citation"})
        self.events[p.id] = [(s.tenant_id, real.Event(
            id=real.uuid7(), machine_id=p.machine_id, parameter_id=p.id, parameter_name=p.name, unit=p.unit,
            kind=e.kind, rule_id=e.rule_id, title=e.title, direction=e.direction, start_ts=e.start_ts,
            end_ts=e.end_ts, sample_count=e.sample_count, peak=e.peak, limit_value=e.limit_value,
            citation=e.citation, created_at=_now())) for e in events]
        return self._put(s, dataclasses.replace(
            p, status=ev.status, flag_count=ev.flag_count, event_count=len(events), cpk=ev.cpk, center=ev.center,
            ucl=ev.ucl, lcl=ev.lcl, evaluated_at=_now()))

    def list_events(self, s, machine_id, *, parameter_id=None, cursor=None, limit=None):
        items = [e for evs in self.events.values() for t, e in evs
                 if t == s.tenant_id and str(e.machine_id) == str(machine_id)
                 and (parameter_id is None or str(e.parameter_id) == str(parameter_id))]
        items.sort(key=lambda e: (e.start_ts, e.id), reverse=True)
        try:
            return self.db.page(items, cursor, limit)
        except store.StoreInvalidCursor:
            raise StoreInvalidCursor("invalid pagination cursor") from None


def install_fake_process(monkeypatch, db) -> FakeProcessParams:
    fake = FakeProcessParams(db)
    monkeypatch.setattr(store, "process_params", fake, raising=False)
    return fake


def drift_csv(n: int = 120, drift_from: int = 60) -> str:
    """Synthetic wide historian export: a stable barrel temperature and a hold pressure that drifts
    upward from sample `drift_from` (one sample per minute). Deterministic, no randomness."""
    wiggle = (0.2, -0.2, 0.1, -0.1)
    lines = ["Timestamp,Barrel temp [degC],Hold pressure (bar)"]
    for i in range(n):
        ts = f"2026-11-02T{8 + i // 60:02d}:{i % 60:02d}:00Z"
        temp = 210 + wiggle[i % 4]
        press = 85 + wiggle[(i + 1) % 4] + (0.06 * (i - drift_from) if i >= drift_from else 0)
        lines.append(f"{ts},{temp:.2f},{press:.2f}")
    return "\n".join(lines) + "\n"
