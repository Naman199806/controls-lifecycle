"""run_suggestions: the weekly (and on demand) suggestions run for every line (brief 154).

For one line, four producers read what the app already keeps and hand it to the adapters in ``rules.suggestions``,
which decide with existing rules:

* repeat stops: the line's stop log for the last 30 days (``store.kpis``); with no stop log, the machines' failures
  (corrective work orders and incidents, ``store.pm_plans.failures``), never both;
* PMs to change: the PM optimiser's open recommendations (``store.pm_plans``, brief 94);
* spares at risk: the plant's spares recommendations (``rules.spares``, the same inputs as GET
  /plants/{id}/spares/recommendations), kept to parts installed on this line;
* what changed this week: two weeks of stops and the line's change records (``store.cockpit``: PLC changes, approved
  changes, parameter events).

``rules.suggestions.plan_sync`` then decides what is created, refreshed or expired, and ``store.suggestions.apply_sync``
writes it in the line's tenant session (RLS). A producer that fails is logged and skipped: the other producers still
run, and that producer's open cards are not expired. One line or tenant failing never blocks the others.

No model is called and no titles are generated: titles come from the rules. Read-only toward plant systems: nothing is
written to a PLC, MES or CMMS. Runs as ``worker.run_suggestions``: weekly from celery beat (Monday 05:30 UTC, see the
PR integration notes for the beat entry, the ``KINDS`` entry and the ``include`` entry), and on demand for one line
through ``POST /lines/{id}/suggestions/run``.
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional, Protocol
from uuid import UUID

from rules import suggestions as sg
from rules.kpi import Stop

from worker import logs
from worker.app import app

KIND = "run_suggestions"
UTC = timezone.utc
STOP_DAYS = sg.LOOKBACK_DAYS
CHANGE_DAYS = sg.WEEK_DAYS + sg.DRIVER_DAYS
MAX_LINES_PER_TENANT = 500
MAX_PM_RECS = 200

log = logging.getLogger("worker.suggestions")


# ---- what the producers read -------------------------------------------------------------------------------

class LineReader(Protocol):
    """Everything a run reads for one line, already in the adapters' shapes."""
    def machine_names(self, line_id: UUID) -> dict[str, str]: ...
    def stops(self, line_id: UUID, since: datetime, until: datetime) -> list[Stop]: ...
    def pm_recommendations(self, line_id: UUID) -> list[sg.PmRec]: ...
    def spares(self, line_id: UUID, now: datetime) -> tuple[str, list[sg.SpareRisk]]: ...
    def changes(self, line_id: UUID, since: datetime) -> list[sg.ChangeRec]: ...


class SuggestionRepo(Protocol):
    def for_sync(self, line_id: UUID, now: datetime) -> list[sg.Existing]: ...
    def apply(self, line_id: UUID, plan: sg.SyncPlan, now: datetime) -> dict[str, int]: ...


@dataclass
class LineRun:
    line_id: UUID
    drafts: list[sg.Draft] = field(default_factory=list)
    kinds_run: set[str] = field(default_factory=set)
    failed: list[str] = field(default_factory=list)


def produce(reader: LineReader, line_id: UUID, now: datetime) -> LineRun:
    """Every producer for one line. A failing producer is recorded, not raised."""
    run = LineRun(line_id)
    lid = str(line_id)
    cache: dict[str, Any] = {}

    def names() -> dict[str, str]:
        if "names" not in cache:
            cache["names"] = reader.machine_names(line_id)
        return cache["names"]

    def stops() -> list[Stop]:
        if "stops" not in cache:
            cache["stops"] = reader.stops(line_id, now - timedelta(days=STOP_DAYS), now)
        return cache["stops"]

    def spares() -> list[sg.Draft]:
        plant_id, items = reader.spares(line_id, now)
        return sg.spare_suggestions(lid, plant_id, items)

    producers: list[tuple[str, Callable[[], list[sg.Draft]]]] = [
        ("repeat_stop", lambda: sg.repeat_stop_suggestions(lid, stops(), names(), as_of=now)),
        ("pm_change", lambda: sg.pm_change_suggestions(lid, reader.pm_recommendations(line_id))),
        ("spare_at_risk", spares),
        ("week_change", lambda: sg.week_change_suggestions(
            lid, stops(), names(), reader.changes(line_id, now - timedelta(days=CHANGE_DAYS)), as_of=now)),
    ]
    for kind, fn in producers:
        try:
            run.drafts += fn()
            run.kinds_run.add(kind)
        except Exception as e:  # noqa: BLE001 - one producer never blocks the others
            run.failed.append(kind)
            logs.log_event("suggestions_producer_failed", logging.WARNING, kind=kind, error_class=type(e).__name__)
    return run


def run_line(reader: LineReader, repo: SuggestionRepo, line_id: UUID, now: datetime) -> dict[str, int]:
    """Produce, plan and write one line's suggestions. Returns counts only (no customer data)."""
    run = produce(reader, line_id, now)
    plan = sg.plan_sync(run.drafts, repo.for_sync(line_id, now), as_of=now, kinds_run=run.kinds_run)
    out = dict(repo.apply(line_id, plan, now))
    out["producers_failed"] = len(run.failed)
    return out


# ---- the store-backed reader and repo ----------------------------------------------------------------------

def _stop(e: Any) -> Stop:
    return Stop(line_id=str(e.line_id) if e.line_id else None, machine_id=str(e.machine_id) if e.machine_id else None,
                start=e.started_at, end=e.ended_at, planned=bool(e.planned), reason_code=e.reason_code,
                reason_text=e.reason_text, ref=f"downtime_event:{e.id}")


def _failure_stop(line_id: UUID, machine_id: UUID, f: Any) -> Stop:
    end = f.at + timedelta(minutes=f.repair_minutes) if f.repair_minutes and f.repair_minutes > 0 else f.at + timedelta(minutes=1)
    return Stop(line_id=str(line_id), machine_id=str(machine_id), start=f.at, end=end, planned=False,
                reason_code=f.fault_code, reason_text=None, ref=f"{f.source}:{f.id}")


class StoreLineReader:
    """``LineReader`` over the store, in one tenant session (RLS)."""

    def __init__(self, s: Any):
        self.s = s

    def machine_names(self, line_id):
        from store import pm_plans

        return {str(m.id): m.name for m in pm_plans.line_machines(self.s, line_id)}

    def stops(self, line_id, since, until):
        from store import kpis, pm_plans

        got = [_stop(e) for e in kpis.events_for_line(self.s, line_id, since, until)]
        if got:
            return got
        out: list[Stop] = []           # no stop log: the failure records stand in (never both)
        for m in pm_plans.line_machines(self.s, line_id):
            out += [_failure_stop(line_id, m.id, f) for f in pm_plans.failures(self.s, m.id, since=since, until=until)]
        return out

    def pm_recommendations(self, line_id):
        from store import pm_plans

        page = pm_plans.list_recommendations(self.s, line_id=line_id, status="proposed", limit=MAX_PM_RECS)
        out = []
        for r in page.items:
            d = r.detail or {}
            ev = tuple((str(x.get("ref") or ""), str(x.get("label") or "")) for x in d.get("evidence") or []
                       if isinstance(x, dict) and x.get("ref"))
            out.append(sg.PmRec(id=str(r.id), machine_id=str(r.machine_id), machine=r.machine_name or "this machine",
                                title=r.title, action=r.action, current_interval_days=r.current_interval_days,
                                proposed_interval_days=r.proposed_interval_days, data_status=r.data_status,
                                rule_id=r.rule_id, status=r.status, reasons=tuple(str(x) for x in d.get("reasons") or []),
                                evidence=ev))
        return out

    def spares(self, line_id, now):
        import store
        from rules import failure_history
        from rules.spares import InstalledUnit, ShelfStock, recommend_spares
        from store import alerts, work_orders

        line = store.lines.get(self.s, line_id)
        facts = alerts.scan_facts(self.s)
        devices = [d for d in facts.devices if d.plant_id == line.plant_id]
        mine = {str(m) for m in self.machine_names(line_id)}
        on_line = [d for d in devices if str(d.machine_id) in mine]
        if not on_line:
            return str(line.plant_id), []
        history = work_orders.history_for_devices(self.s, [d.id for d in devices])
        units = [InstalledUnit(
            device_id=str(d.id), raw_catalog_number=d.raw_catalog_number, vendor=d.vendor or "",
            machine_id=str(d.machine_id), criticality=d.criticality, lifecycle_status=d.lifecycle_status,
            lifecycle_source_url=d.lifecycle_source_url, last_time_buy=d.lifecycle_last_time_buy,
            failures=failure_history(history.get(d.id, ()), as_of=now) if history.get(d.id) else None,
        ) for d in devices]
        shelf = [ShelfStock(raw_catalog_number=sp.raw_catalog_number, quantity=sp.quantity,
                            manufacturer=sp.manufacturer, description=getattr(sp, "description", None))
                 for sp in facts.spares if sp.plant_id == line.plant_id]
        report = recommend_spares(units, shelf, as_of=now)
        out = []
        for i in report.items:
            here = [d for d in on_line if d.catalog_number == i.base_catalog_number and (d.series or None) == (i.series or None)]
            if not here:
                continue
            out.append(sg.SpareRisk(
                catalog_number=i.catalog_number, description=i.description, priority=i.priority, shortfall=i.shortfall,
                target_qty=i.target_qty, on_shelf=i.on_shelf, installed_qty=i.installed_qty,
                lifecycle_status=i.lifecycle_status, action=i.action, reasons=tuple(i.reasons),
                devices=tuple((f"device:{d.id}", f"{d.name} on {d.machine_name}") for d in here)))
        return str(line.plant_id), out

    def changes(self, line_id, since):
        from store import cockpit as ck

        out = [sg.ChangeRec(ref=f"plc_change:{c.id}", when=c.created_at, machine_id=str(c.machine_id),
                            title=f"PLC change on {c.machine}" + (f" ({c.filename})" if c.filename else ""))
               for c in ck.plc_changes(self.s, line_id, since)]
        out += [sg.ChangeRec(ref=f"change_request:{c.id}", when=c.merged_at, title=f"Approved change: {c.title}")
                for c in ck.main_changes(self.s, line_id, since)]
        out += [sg.ChangeRec(ref=f"parameter_event:{p.id}", when=p.start_ts, machine_id=str(p.machine_id),
                             title=f"{p.title} on {p.machine}")
                for p in ck.parameter_events(self.s, line_id, since)]
        return out


def _payload(d: sg.Draft):
    from store.suggestions import SuggestionIn

    return SuggestionIn(kind=d.kind, dedupe_key=d.dedupe_key, title=d.title, why=d.why, rule=d.rule,
                        action={"label": d.action.label, "href": d.action.href},
                        citations=[{"ref": c.ref, "label": c.label} for c in d.citations])


class StoreSuggestionRepo:
    def __init__(self, s: Any):
        self.s = s

    def for_sync(self, line_id, now):
        from store import suggestions as st

        return [sg.Existing(id=str(r.id), kind=r.kind, dedupe_key=r.dedupe_key, status=r.status,
                            expires_at=r.expires_at, decided_at=r.decided_at)
                for r in st.for_sync(self.s, line_id, now=now)]

    def apply(self, line_id, plan, now):
        from store import suggestions as st

        r = st.apply_sync(self.s, line_id, create=[_payload(d) for d in plan.create],
                          refresh=[(UUID(i), _payload(d)) for i, d in plan.refresh],
                          expire=[(UUID(i), why) for i, why in plan.expire],
                          expires_at=plan.expires_at or now + timedelta(days=sg.EXPIRE_DAYS), now=now)
        return {"created": r.created, "refreshed": r.refreshed, "expired": r.expired}


def run_store_line(tenant_session: Callable[[], Any], line_id: UUID, now: datetime) -> dict[str, int]:
    """One line in one tenant session: reads and the write commit together."""
    with tenant_session() as s:
        return run_line(StoreLineReader(s), StoreSuggestionRepo(s), line_id, now)


def _tenant_lines(tenant_session: Callable[[], Any]) -> list[UUID]:
    import store

    out: list[UUID] = []
    cursor = None
    with tenant_session() as s:
        while len(out) < MAX_LINES_PER_TENANT:
            page = store.lines.list(s, cursor=cursor, limit=200)
            out += [ln.id for ln in page.items]
            cursor = page.next_cursor
            if not cursor:
                break
    return out[:MAX_LINES_PER_TENANT]


def run_all(engine: Any, *, at: Optional[datetime] = None) -> dict[str, int]:
    """Every line of every tenant, each line in its own transaction. Counts only."""
    import store
    import store.alerts as alerts

    now = at or datetime.now(UTC)
    with store.service_session(engine) as svc:
        targets = alerts.schedule_targets(svc)
    totals: Counter = Counter()
    for tgt in targets:
        ts = (lambda tgt=tgt: store.tenant_session(engine, tgt.tenant_id, tgt.user_id))
        try:
            line_ids = _tenant_lines(ts)
        except Exception as e:  # noqa: BLE001 - one tenant never blocks the others
            totals["tenant_errors"] += 1
            logs.log_event("suggestions_tenant_failed", logging.WARNING, error_class=type(e).__name__)
            continue
        for line_id in line_ids:
            try:
                for k, v in run_store_line(ts, line_id, now).items():
                    totals[k] += v
                totals["lines"] += 1
            except Exception as e:  # noqa: BLE001 - one line never blocks the others
                totals["line_errors"] += 1
                logs.log_event("suggestions_line_failed", logging.WARNING, error_class=type(e).__name__)
        totals["tenants"] += 1
    logs.log_event("suggestions_run", logging.INFO, **dict(totals))
    return dict(totals)


@app.task(name=f"worker.{KIND}", acks_late=True)
def run_suggestions(line_id: Optional[str] = None, tenant_id: Optional[str] = None,
                    requested_by: Optional[str] = None, **_ignored: Any) -> dict[str, int]:
    """Beat (weekly, no arguments): every line of every tenant. On demand (from the API): one line, run in the
    tenant session of the person who asked (``requested_by``), so RLS applies as for them."""
    import store

    from worker.jobs import _store_engine

    engine = _store_engine()
    if line_id and tenant_id and requested_by:
        ts = (lambda: store.tenant_session(engine, UUID(str(tenant_id)), UUID(str(requested_by))))
        out = run_store_line(ts, UUID(str(line_id)), datetime.now(UTC))
        logs.log_event("suggestions_run_line", logging.INFO, **out)
        return out
    return run_all(engine)


__all__ = ["KIND", "LineReader", "LineRun", "StoreLineReader", "StoreSuggestionRepo", "SuggestionRepo", "produce",
           "run_all", "run_line", "run_store_line", "run_suggestions"]
