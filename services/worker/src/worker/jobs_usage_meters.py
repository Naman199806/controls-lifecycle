"""Maintenance by usage (brief 217): read the meters, and open one PM ticket when a plan comes due.

refresh_usage_pm   Every 15 minutes, per machine with a usage plan: recompute the signal meters' daily usage from the
                   stored raw values (the last day or two; 14 days the first time), mark a meter "check this" when the
                   brief 214 rules flag its signal, then for each due plan open ONE Work order labelled PM, routed by
                   the plant's rules (200). A limit reached only on a flagged meter is left as a suggestion for a
                   person. Running it again changes nothing.

Fixed rules (``rules.usage_meters``), no LLM. Read-only toward plant systems. One failing machine is logged and
skipped, never the whole run.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from uuid import UUID

from worker import logs
from worker.app import app
from worker.jobs import _store_engine, run_job

log = logging.getLogger("worker.usage_meters")

SYSTEM_NAME = "Racklore"
BACKFILL_DAYS = 14
CHECK_WINDOW = timedelta(hours=24)


def _number_param(params: dict, key: str) -> Optional[float]:
    v = params.get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _state_rule(params: dict) -> Any:
    from rules.signals import DEFAULT_STATE_RULE, StateRule

    keys = ("running", "stopped", "faulted", "idle")
    if not any(params.get(k) for k in keys):
        return DEFAULT_STATE_RULE
    try:
        return StateRule(**{k: tuple(params.get(k) or ()) for k in keys})
    except ValueError:
        return DEFAULT_STATE_RULE


def _trust(s: Any, line_id: UUID, now: datetime, dq_store: Any) -> tuple[dict[str, list[str]], set[str]]:
    """Brief 214 on the line's last 24 h: (address -> problem titles, addresses with values)."""
    from rules import data_quality as dq

    inputs = dq_store.line_inputs(s, line_id, now - CHECK_WINDOW, now + timedelta(minutes=10))
    a = dq.assess_inputs(inputs, start=now - CHECK_WINDOW, end=now, now=now)
    problems: dict[str, list[str]] = {}
    for f in a.findings:
        if f.severity == "problem" and f.address:
            text = f"{dq.ROLE_LABELS.get(f.role, 'signal')}: {f.title.lower()}"
            if text not in problems.setdefault(f.address, []):
                problems[f.address].append(text)
    return problems, {r.address for r in inputs.samples}


def _silences(machine_id: UUID, sig: Any, data: list, now: datetime) -> list[tuple[datetime, datetime]]:
    """When the machine's good counter, which reports all the time, sent nothing (brief 214's gap rule): the state is
    not known then, so run hours are not counted across it. Over the same days that are recomputed."""
    from rules import data_quality as dq

    spec = dq.SignalSpec(sig.address, str(machine_id), sig.role)
    return [(f.start, f.end or now) for f in dq.check_signal(spec, data, now=now) if f.code == "gap"]


def refresh_meters(s: Any, machine_id: UUID, now: datetime, *, store: Any, dq_store: Any) -> None:
    """Recompute the machine's signal meters and their trust."""
    from rules import data_quality as dq
    from rules import usage_meters as um

    meters = store.meters(s, [machine_id])
    sigs = store.signals(s, machine_id)
    live = [m for m in meters if store.has_signal(sigs, m.kind)]
    for m in meters:
        if m not in live and m.check_reason:
            store.set_check(s, m.id, None)                 # read by hand now: nothing to flag
    if not live:
        return
    line_id = store.machine(s, machine_id).line_id
    problems, with_values = _trust(s, line_id, now, dq_store)
    counter = store.signal_for(sigs, "parts", "good_count")
    today = now.date()
    for m in live:
        first = today - timedelta(days=BACKFILL_DAYS)
        if m.computed_to is not None:
            first = max(first, min(m.computed_to, today) - timedelta(days=1))
        used = [sig for role in store.SIGNAL_ROLES[m.kind] if (sig := store.signal_for(sigs, m.kind, role))]
        # days whose values were removed keep the usage counted from them (brief 376)
        kept = store.kept_from(s, [sig.connection_id for sig in used + ([counter] if counter else [])])
        if kept is not None:
            whole = kept.date() if kept == um.day_start(kept.date()) else kept.date() + timedelta(days=1)
            first = max(first, min(whole, today))
        start = um.day_start(first)
        usage: dict = {}
        holes = []
        if m.kind == "run_hours" and counter is not None:
            holes = _silences(machine_id, counter, [dq.Sample(r.ts, r.value, r.received_at)
                                                    for r in store.samples(s, counter, start, now)], now)
        for sig in used:
            data = [dq.Sample(r.ts, r.value, r.received_at) for r in store.samples(s, sig, start, now)]
            if m.kind == "run_hours":
                got = um.daily_run_hours(data, start=start, end=now, rule=_state_rule(sig.params), gaps=holes)
            else:
                got = um.daily_counts(data, start=start, end=now, counter_max=_number_param(sig.params, "counter_max"))
            for d, n in got.items():
                usage[d] = usage.get(d, 0.0) + n
        if m.kind == "cycles":
            usage = {d: n / m.per_cycle for d, n in usage.items()}
        store.replace_signal_usage(s, m.id, first, today, usage)
        reasons = [t for sig in used for t in problems.get(sig.address, [])]
        # a state tag may only report on change; a counter that sent nothing all day is not to be trusted
        reasons += [f"{sig.role.replace('_', ' ')}: no values in the last 24 h" for sig in used
                    if sig.role != "run_state" and sig.address not in with_values]
        store.set_check(s, m.id, "; ".join(reasons) or None)


def evaluate_plans(s: Any, machine_id: UUID, now: datetime, admin_id: UUID, *, store: Any) -> int:
    """Open a ticket for each due plan that has none. Returns how many were made."""
    from rules import usage_meters as um

    today = now.date()
    plans = store.list_plans(s, machine_id=machine_id, limit=100).items
    if not plans:
        return 0
    meters = {m.kind: m for m in store.meters(s, [machine_id])}
    since = min([p.base_on for p in plans])
    used = store.usage(s, [m.id for m in meters.values()], since)
    by_kind = {k: used.get(m.id, {}) for k, m in meters.items()}
    flagged = [k for k, m in meters.items() if m.check_reason]
    made = 0
    for p in plans:
        status = um.evaluate(um.plan_criteria(p, by_kind, today), warn_pct=store.warn_pct(s, p.plant_id))
        if status.state != "due" or not um.may_auto_create(status, flagged):
            continue
        why = f"Due by usage plan \"{p.title}\": {um.due_reason(status)}. Close this ticket when the work is done."
        if store.open_ticket(s, p.id, by=(admin_id, SYSTEM_NAME), why=why) is not None:
            made += 1
    return made


def refresh_machine(s: Any, machine_id: UUID, now: datetime, admin_id: UUID, *, store: Any = None,
                    dq_store: Any = None) -> dict[str, int]:
    """One machine, inside the caller's tenant session."""
    if store is None:
        from store import usage_meters as store
    if dq_store is None:
        from store import data_quality as dq_store
    refresh_meters(s, machine_id, now, store=store, dq_store=dq_store)
    return {"tickets": evaluate_plans(s, machine_id, now, admin_id, store=store)}


def refresh_all(engine, *, now: Optional[datetime] = None,
                refresh: Callable[..., dict[str, int]] = refresh_machine) -> dict[str, int]:
    from store import service_session, tenant_session, usage_meters

    now = now or datetime.now(timezone.utc)
    with service_session(engine) as ss:
        targets = usage_meters.targets(ss)
    total = {"machines": 0, "failed": 0, "tickets": 0}
    for tenant_id, machine_id, admin_id in targets:
        try:
            with tenant_session(engine, tenant_id, admin_id) as s:
                r = refresh(s, machine_id, now, admin_id)
        except Exception as exc:  # noqa: BLE001  one machine must not stop the others
            total["failed"] += 1
            logs.log_event("usage_pm_refresh_failed", logging.ERROR, error_class=type(exc).__name__,
                           tenant_id=str(tenant_id), machine_id=str(machine_id))
            continue
        total["machines"] += 1
        total["tickets"] += r["tickets"]
        if r["tickets"]:
            logs.log_event("usage_pm_ticket_created", tenant_id=str(tenant_id), machine_id=str(machine_id),
                           count=r["tickets"])
    return total


@app.task(bind=True, name="worker.refresh_usage_pm", acks_late=True)
def refresh_usage_pm(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "refresh_usage_pm", job_id, request_id, "all", lambda: refresh_all(_store_engine()))
