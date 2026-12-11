"""Proof on public data (brief 160): replay real line downtime through Racklore and write down what it gets right
and wrong.

    python -m scripts.public_proof.fetch                     # once: download into .public-data/ and check SHA-256
    PUBLIC_PROOF_DATABASE_URL=postgresql://... python -m scripts.public_proof.run

The database must be a local, empty Postgres (the same setup as the e2e tests: migrations are applied when the
schema is missing). The run makes a throwaway tenant there; the URL is never printed.

What runs, all through the app (the API routes, the store and the fixed rules; no notebook arithmetic on our side):
  A. Heavy clay: both stop logs imported as one line with the table import (brief 145), as a person would confirm
     the columns. ``rules.impact`` (brief 140, through the API's adapter) gives downtime minutes recovered per month,
     baseline = the "before" campaign's dates, pilot = the "after" campaign's dates. The same quantity is computed
     independently from the OEE exports' unplanned stop seconds (convert.py), and the gap is reported.
  B. Heavy clay: "what to fix first" from the before log only, ranked the way the cockpit ranks losses
     (``rules.kpi.pareto`` by machine and reason, then ``rules.today.top_losses``), and how much each of the top 5
     shrank in the after log. The plant's Lean Six Sigma project made that change, not Racklore.
  C. PIADE: every downtime interval imported as a stop (machine = equipment_ID, fault code = alarm), one line per
     machine; then a walk forward in time asking the back-up time rule (brief 152, ``estimate_for``) for each stop
     at the moment it started (backtest.py). Compared with a naive baseline, reported even when we lose.
  D. Both: the input-check rules (brief 153) on every import; flagged rows counted by rule, nothing excluded.

Writes ``docs/public-proof/results.json`` (deterministic: no ids, no clock) and renders
``apps/landing/proof.html`` from it. No LLM, no network (the AI column proposer is switched off). Read-only toward
plant systems: nothing here talks to a PLC, MES or CMMS.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
import uuid
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parents[2]
for p in ("packages/parser/src", "packages/rules/src", "packages/store/src", "packages/jobqueue/src",
          "packages/ai/src", "services/api/src"):
    if str(ROOT / p) not in sys.path:
        sys.path.insert(0, str(ROOT / p))

from scripts.public_proof import backtest as bk  # noqa: E402
from scripts.public_proof import convert as cv  # noqa: E402
from scripts.public_proof import fetch as ft  # noqa: E402

METHOD_VERSION = "public-proof-2"   # 2: rerun after the importer and input-check fixes (PR #195)
# The first published run (public-proof-1, before PR #195), kept as history on the page: the import then rebuilt
# each duration from minute-rounded start/end, and input checks read at most 20,000 rows of one import.
HISTORY_PUBLIC_PROOF_1 = {"gap_minutes_per_month": -45.7, "gap_pct": -24.6,
                          "piade_s_1_not_checked": 12614, "piade_s_1_stops": 32614, "row_cap": 20000}
RESULTS = ROOT / "docs" / "public-proof" / "results.json"
PAGE = ROOT / "apps" / "landing" / "proof.html"
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "review:write"})
TOP_N = 5
SAMPLE_PER_MACHINE = 1000     # PIADE backtest: stops estimated per machine (lead decision, brief 160;
                              # first 2,000, cut to 1,000 after full runs were stopped for low memory)
SAMPLE_REDUCED_FROM = 2000    # the size the lead first set, reported on the page
SAMPLE_SEED = "racklore-public-proof-160"
UTC = timezone.utc


def log(msg: str) -> None:
    print(msg, flush=True)


# ---- database and app ---------------------------------------------------------------------------------------

def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def connect(url: str):
    """Engine on a local Postgres; the schema is created from the migrations when it is missing (as in e2e)."""
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    return eng


def make_tenant(engine) -> tuple[str, str]:
    from sqlalchemy import text

    with engine.begin() as conn:
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"Public proof {uid.hex[:8]}"}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


class App:
    """The API routes this replay uses, on a local FastAPI app (api.main is lead-owned), as the e2e tests mount
    them. Every request runs as the throwaway tenant's owner."""

    def __init__(self, engine, tenant: str, user: str) -> None:
        import api.db
        from api.core.auth import Principal
        from api.core.errors import ErrorMiddleware, install_error_handlers
        from api.routes import table_import
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        api.db.get_engine = lambda: engine   # the routes read the engine through this module attribute
        self.engine, self.tenant, self.user = engine, tenant, user
        who = Principal(kind="user", user_id=user, tenant_id=tenant, scopes=SCOPES)
        app = FastAPI()
        install_error_handlers(app)
        app.add_middleware(ErrorMiddleware)
        for r in (table_import.router,):
            for route in r.routes:
                for dep in getattr(getattr(route, "dependant", None), "dependencies", []):
                    if dep.name == "principal":
                        app.dependency_overrides[dep.call] = lambda: who
            app.include_router(r)
        app.dependency_overrides[table_import.get_table_mapping_llm] = lambda: None   # no AI: a person decides
        self.client = TestClient(app, raise_server_exceptions=False)

    def session(self):
        from store import tenant_session

        return tenant_session(self.engine, self.tenant, self.user)


class StepError(RuntimeError):
    pass


def _ok(r, what: str) -> dict:
    if r.status_code >= 300:
        raise StepError(f"{what}: HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


def import_table(app: App, line_id: Any, name: str, data: bytes, mapping_for: Callable[[dict], dict[str, str]]
                 ) -> dict:
    """Preview (what the fixed rules propose), then import with the mapping a person confirms."""
    files = {"file": (name, data, "text/csv")}
    form = {"source_name": name, "target": "stops", "locale": "en-US", "use_ai": "false"}
    pv = _ok(app.client.post(f"/lines/{line_id}/table-import/preview", files=files, data=form), f"preview {name}")
    proposed = {c["header"]: c["field"] for c in pv["columns"]}
    mapping = mapping_for(proposed)
    form = {k: v for k, v in form.items() if k != "use_ai"} | {"mapping": json.dumps(mapping)}
    res = _ok(app.client.post(f"/lines/{line_id}/table-import", files=files, data=form), f"import {name}")
    from store._sql import one_or_none

    with app.session() as s:
        st = one_or_none(s, "select count(*) as n, count(*) filter (where planned) as planned, "
                            "count(*) filter (where machine_id is not null) as matched "
                            "from downtime_event where import_id = :i", i=res["import_id"])
    from store._sql import rows as _rows

    with app.session() as s:
        unmatched = {(r.ref or "(blank)"): r.n for r in _rows(
            s, "select machine_ref as ref, count(*) as n from downtime_event where import_id = :i and machine_id is null "
               "and not planned group by 1 order by 1", i=res["import_id"])}
    unplaced = sorted(h for h, f in proposed.items() if not f and h.strip())
    person = sorted(h for h in mapping if h.strip() and mapping[h] != (proposed.get(h) or "notes"))
    return {
        "file": name,
        "data_rows": res["summary"]["data_rows"],
        "imported": res["imported"],
        "skipped": res["summary"]["skipped"],
        "skip_reasons": {x["code"]: len(x["rows"]) for x in res["summary"]["reasons"]},
        "stored": st.n,
        "stored_planned": st.planned,
        "stored_unplanned": st.n - st.planned,
        "merged_on_import": res["imported"] - st.n,
        "matched_machines": st.matched,
        "unmatched_unplanned_by_name": unmatched,
        "date_order": pv["date_order"],
        "rules_left_unplaced": unplaced,
        "mapped_by_person": {h: mapping[h] for h in person},
        "_import_id": res["import_id"],
    }


def input_checks(app: App, line_id: Any, import_id: str) -> dict:
    """Brief 153's rules on one import, as the "after an import" screen runs them. Every flagged row is counted
    (the screen lists at most 1,000; the count here is complete). Nothing is excluded."""
    from collections import Counter

    from api.routes import input_checks as icr

    icr.MAX_ROWS_SHOWN = 10 ** 9
    with app.session() as s:
        out = icr.check_import(s, uuid.UUID(str(line_id)), "mes", uuid.UUID(str(import_id)))
    by_rule = Counter(f.rule for r in out.rows for f in r.flags)
    from store import input_checks as ics
    from store._sql import one_or_none

    with app.session() as s:
        unplanned = one_or_none(s, "select count(*) as n from downtime_event where import_id = :i and not planned",
                                i=import_id).n
    return {"checked": out.checked, "unplanned_in_import": unplanned, "rows_total": out.rows_total,
            "not_checked": max(unplanned - out.checked, 0), "row_cap": ics.MAX_IMPORT_ROWS,
            "flagged_rows": out.flagged, "flags_by_rule": dict(sorted(by_rule.items())), "excluded": 0}


# ---- A, B and D: heavy clay -----------------------------------------------------------------------------------

def _window_bounds(w) -> tuple[datetime, datetime]:
    return (datetime.combine(w.start, dtime.min, tzinfo=UTC),
            datetime.combine(w.end + timedelta(days=1), dtime.min, tzinfo=UTC))


def _losses(app: App, line_id: Any, w, by: str) -> dict[str, dict]:
    """Unplanned minutes in window ``w``, keyed and labelled like the cockpit's loss list."""
    from rules.kpi import pareto
    from store import kpis as kpi_store

    from api.routes.kpis import _machine_names, _stops

    lo, hi = _window_bounds(w)
    with app.session() as s:
        events = kpi_store.events_for_line(s, line_id, lo, hi)
        names = _machine_names(s, events)
    rows = {}
    for p in pareto(_stops(events), by, start=lo, end=hi):
        machine = names.get(p.machine_id) if p.machine_id else None
        reason = p.reason_code or p.reason_text or ""
        label = f"{machine or 'Line'} · {reason}" if by == "machine_reason" else (machine or "Line (no machine)")
        rows[label] = {"label": label, "minutes": float(p.minutes), "stops": p.events}
    return rows


def _shrink(before: dict, after: Optional[dict], bdays: int, adays: int) -> dict:
    bm = cv.per_month(before["minutes"], bdays)
    am = cv.per_month(after["minutes"], adays) if after else 0.0
    return {"label": before["label"],
            "before_minutes": round(before["minutes"], 1), "before_stops": before["stops"],
            "before_minutes_per_month": cv._round(bm),
            "after_minutes": round(after["minutes"], 1) if after else 0.0, "after_stops": after["stops"] if after else 0,
            "after_minutes_per_month": cv._round(am),
            "change_pct": cv._round((am - bm) / bm * 100, 0) if bm else None}


def heavy_clay(app: App, folder: Path, errors: list[dict]) -> dict:
    from rules import impact
    from rules import today as td
    from store import lines, machines, plants

    from api.reports.impact import line_impact

    before_log = cv.read_stop_log(folder / "DowntimeDataset.csv")
    after_log = cv.read_stop_log(folder / "DowntimeDataset_afterLSS.csv")
    oee_b, oee_a = cv.read_oee(folder / "OEEdataset.csv"), cv.read_oee(folder / "OEEdataset_afterLSS.csv")
    bw = impact.ImpactWindow(before_log.first_day, before_log.last_day)
    aw = impact.ImpactWindow(after_log.first_day, after_log.last_day)
    locations = sorted(set(before_log.locations) | set(after_log.locations))
    with app.session() as s:
        plant = plants.create(s, "Heavy clay plant (public dataset)")
        line = lines.create(s, plant.id, "Brick line, extrusion-cutting")
        for loc in locations:
            machines.create(s, line.id, loc)
    out: dict[str, Any] = {
        "line": {"machines": locations, "note": "One machine per stop location the logs name (where the stop's cause "
                                                "started, as the operator entered it)."},
        "files": {
            "before": {"rows": len(before_log.rows), "first_day": bw.start.isoformat(), "last_day": bw.end.isoformat(),
                       "window_days": bw.days, "stop_types": before_log.stop_types},
            "after": {"rows": len(after_log.rows), "first_day": aw.start.isoformat(), "last_day": aw.end.isoformat(),
                      "window_days": aw.days, "stop_types": after_log.stop_types},
            "oee_before": {"days": oee_b.days, "first_day": oee_b.first_day.isoformat(),
                           "last_day": oee_b.last_day.isoformat()},
            "oee_after": {"days": oee_a.days, "first_day": oee_a.first_day.isoformat(),
                          "last_day": oee_a.last_day.isoformat()},
        },
    }

    imports = {}
    for key, name in (("before", "DowntimeDataset.csv"), ("after", "DowntimeDataset_afterLSS.csv")):
        log(f"heavy clay: importing {name}")
        try:
            headers = (before_log if key == "before" else after_log).headers
            imports[key] = import_table(app, line.id, name, (folder / name).read_bytes(),
                                        lambda proposed, h=headers: cv.heavy_clay_mapping(h, proposed))
            log_types = (before_log if key == "before" else after_log).stop_types
            unplanned = sum(n for t, n in log_types.items() if t.lower() == "unplanned")
            imports[key]["stop_types_kept"] = (imports[key]["stored_unplanned"] == unplanned)
        except Exception as e:  # noqa: BLE001 - real data breaking the app is a finding, not a crash
            errors.append(_err(f"heavy_clay.import.{key}", e))
    out["import"] = {k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in imports.items()}

    # A. impact against the OEE exports
    log("heavy clay: impact")
    try:
        with app.session() as s:
            r = line_impact(s, line.id, baseline=bw, pilot=aw)
        ind = cv.independent_recovered(oee_b, oee_a, before_days=bw.days, after_days=aw.days)
        ours = {"status": r.status, "source": r.source,
                "before_minutes_per_month": r.baseline.downtime_minutes_per_month,
                "after_minutes_per_month": r.pilot.downtime_minutes_per_month,
                "recovered_minutes_per_month": r.recovered_minutes_per_month,
                "from_faster_fixes": r.recovered_from_faster_fixes, "from_fewer_stops": r.recovered_from_fewer_stops,
                "stops_before": r.baseline.stops, "stops_after": r.pilot.stops,
                "downtime_minutes_before": r.baseline.downtime_minutes,
                "downtime_minutes_after": r.pilot.downtime_minutes,
                "mttr_before_minutes": r.mttr_before_minutes, "mttr_after_minutes": r.mttr_after_minutes,
                "repeat_stops_before": r.repeat_stops_before, "repeat_stops_after": r.repeat_stops_after,
                "checks": [{"key": c.key, "ok": c.ok, "message": c.message} for c in r.checks],
                "formula": next((f.formula for f in r.figures if f.key == "recovered"), None)}
        gap = (None if r.recovered_minutes_per_month is None else
               cv._round(r.recovered_minutes_per_month - ind["recovered_minutes_per_month"]))
        out["impact"] = {
            "windows": {"baseline": [bw.start.isoformat(), bw.end.isoformat(), bw.days],
                        "pilot": [aw.start.isoformat(), aw.end.isoformat(), aw.days]},
            "ours": ours,
            "independent": {**ind, "unplanned_minutes_before": cv._round(oee_b.unplanned_seconds / 60),
                            "unplanned_minutes_after": cv._round(oee_a.unplanned_seconds / 60),
                            "source": "OEE exports, column 'Sum of unplannedStopsTimeSec', summed per campaign"},
            "gap_minutes_per_month": gap,
            "gap_pct": (None if gap is None or not ind["recovered_minutes_per_month"] else
                        cv._round(gap / ind["recovered_minutes_per_month"] * 100)),
            "before_gap_minutes_per_month": cv._round(ours["before_minutes_per_month"] - ind["before_minutes_per_month"]),
            "per_shift_day": {
                "note": ("Unplanned stop minutes per working day (one shift a day, the OEE files' day count). "
                         "'stop_log_duration_column' adds the log's own duration column, without the app."),
                "shift_days_before": oee_b.days, "shift_days_after": oee_a.days,
                "racklore_before": cv._round(r.baseline.downtime_minutes / oee_b.days),
                "racklore_after": cv._round(r.pilot.downtime_minutes / oee_a.days),
                "stop_log_duration_column_before": cv._round(before_log.unplanned_minutes / oee_b.days),
                "stop_log_duration_column_after": cv._round(after_log.unplanned_minutes / oee_a.days),
                "oee_before": cv._round(oee_b.unplanned_seconds / 60 / oee_b.days),
                "oee_after": cv._round(oee_a.unplanned_seconds / 60 / oee_a.days),
            },
            "rounding": {
                "note": ("The logs' start and end times are to the minute; their duration column is to 0.1 min. The "
                         "table import now takes the duration column when it agrees with end minus start within a "
                         "minute. These are the log's duration column minus Racklore's stored minutes."),
                "minutes_lost_before": cv._round(before_log.unplanned_minutes - r.baseline.downtime_minutes),
                "minutes_lost_after": cv._round(after_log.unplanned_minutes - r.pilot.downtime_minutes),
                "per_stop_before": cv._round((before_log.unplanned_minutes - r.baseline.downtime_minutes)
                                             / max(r.baseline.stops, 1), 2),
                "per_stop_after": cv._round((after_log.unplanned_minutes - r.pilot.downtime_minutes)
                                            / max(r.pilot.stops, 1), 2),
            },
            "after_gap_minutes_per_month": cv._round(ours["after_minutes_per_month"] - ind["after_minutes_per_month"]),
            "history_public_proof_1": HISTORY_PUBLIC_PROOF_1,
        }
    except Exception as e:  # noqa: BLE001
        errors.append(_err("heavy_clay.impact", e))

    # B. what to fix first, ranked on the before log only
    log("heavy clay: what to fix first")
    try:
        before = _losses(app, line.id, bw, "machine_reason")
        after = _losses(app, line.id, aw, "machine_reason")
        ranked = td.top_losses([dict(v, key=k) for k, v in before.items()],
                               cost_per_hour=0.0, limit=TOP_N)
        top = [_shrink(before[x["key"]], after.get(x["key"]), bw.days, aw.days) for x in ranked]
        bl, al = _losses(app, line.id, bw, "machine"), _losses(app, line.id, aw, "machine")
        by_loc = sorted((_shrink(v, al.get(k), bw.days, aw.days) for k, v in bl.items()),
                        key=lambda x: (-x["before_minutes"], x["label"]))
        tb = sum(x["before_minutes_per_month"] for x in top)
        ta = sum(x["after_minutes_per_month"] for x in top)
        out["what_to_fix_first"] = {
            "ranked_on": "before log only", "top": top, "by_location": by_loc,
            "top_before_minutes_per_month": cv._round(tb), "top_after_minutes_per_month": cv._round(ta),
            "top_change_pct": cv._round((ta - tb) / tb * 100, 0) if tb else None,
            "relabels": cv.relabels(before_log, after_log),
            "credit": ("The change between the two campaigns came from the plant's own Lean Six Sigma project. "
                       "Racklore played no part in it; this only checks that the ranking pointed at losses that "
                       "mattered."),
        }
    except Exception as e:  # noqa: BLE001
        errors.append(_err("heavy_clay.what_to_fix_first", e))

    # D. input checks
    out["input_checks"] = {}
    for key, imp in imports.items():
        log(f"heavy clay: input checks {key}")
        try:
            out["input_checks"][key] = input_checks(app, line.id, imp["_import_id"])
        except Exception as e:  # noqa: BLE001
            errors.append(_err(f"heavy_clay.input_checks.{key}", e))
    return out


# ---- C and D: PIADE ---------------------------------------------------------------------------------------------

def _second(t: datetime) -> datetime:
    return t.replace(microsecond=0)


def piade(app: App, folder: Path, errors: list[dict], *, progress_every: int = 500) -> dict:
    from store import lines, machines, plants

    from api.routes.back_up_time import estimate_for
    from store._sql import rows

    got = cv.read_piade(folder / "raw_data.csv")
    out: dict[str, Any] = {"rows": got.rows, "type_counts": dict(sorted(got.type_counts.items())),
                           "downtime_stops": len(got.stops), "unreadable_downtime_rows": got.skipped,
                           "import": {}, "input_checks": {}}
    with app.session() as s:
        plant = plants.create(s, "Packaging plant (PIADE public dataset)")
    by_machine: dict[str, list[cv.PiadeStop]] = {}
    for st in got.stops:
        by_machine.setdefault(st.machine, []).append(st)
    outcomes: list[bk.Outcome] = []
    for m, stops in sorted(by_machine.items()):
        log(f"piade {m}: importing {len(stops)} stops")
        with app.session() as s:
            line = lines.create(s, plant.id, f"Machine {m}")
            mach = machines.create(s, line.id, m)
        try:
            imp = import_table(app, line.id, f"piade_{m}_downtime.csv", cv.piade_stop_table(stops),
                               lambda proposed: dict(cv.PIADE_MAPPING))
        except Exception as e:  # noqa: BLE001
            errors.append(_err(f"piade.import.{m}", e))
            continue
        out["import"][m] = {k: v for k, v in imp.items() if not k.startswith("_")}

        # C. the walk. The app stored each start to the second, so each stop is estimated at its stored start
        # (the app's rule counts stops that started strictly before); the actual is the dataset's own elapsed.
        walk_stops = [bk.WalkStop(ref=str(x.row), machine=m, fault=x.alarm, start=_second(x.start),
                                  end=_second(x.start) + timedelta(milliseconds=x.elapsed_ms)) for x in stops]
        t0, n = time.monotonic(), [0]
        with app.session() as s:
            def est(w: bk.WalkStop) -> bk.AppEstimate:
                e = estimate_for(s, line_id=line.id, machine_id=mach.id, fault_code=w.fault, at=w.start)
                n[0] += 1
                if progress_every and n[0] % progress_every == 0:
                    log(f"piade {m}: {n[0]} estimates ({time.monotonic() - t0:.0f} s)")
                # the stored end of every past stop used (the API rounds minutes to 0.1, too coarse for this check)
                ids = [u.ref.split(":", 1)[1] for u in e.stops if u.ref.startswith("downtime_event:")]
                ends = [r.ended_at for r in rows(s, "select ended_at from downtime_event where id = any(cast(:ids as uuid[]))",
                                                 ids=ids)] if ids else []
                return bk.AppEstimate(e.median_minutes, e.p75_minutes, e.basis, e.count,
                                      max((u.started_at for u in e.stops), default=None), max(ends, default=None))
            try:
                chosen = bk.sample([w.ref for w in walk_stops], SAMPLE_PER_MACHINE, f"{SAMPLE_SEED}:{m}")
                out.setdefault("sample", {})[m] = {"stops": len(walk_stops), "estimated_sample": len(chosen)}
                outcomes += bk.walk(walk_stops, est, include=chosen)
            except Exception as e:  # noqa: BLE001
                errors.append(_err(f"piade.backtest.{m}", e))
        log(f"piade {m}: input checks")
        try:
            out["input_checks"][m] = input_checks(app, line.id, imp["_import_id"])
        except Exception as e:  # noqa: BLE001
            errors.append(_err(f"piade.input_checks.{m}", e))
    s = out.get("sample", {})
    out["sample_info"] = {"per_machine": SAMPLE_PER_MACHINE, "reduced_from": SAMPLE_REDUCED_FROM, "seed": SAMPLE_SEED,
                          "sampled": sum(v["estimated_sample"] for v in s.values()),
                          "of_stops": sum(v["stops"] for v in s.values()),
                          "note": ("A fixed random sample of stops per machine is estimated (same seed, same sample "
                                   "every run); each estimate still uses all earlier stops of that machine as "
                                   "history, sampled or not.")}
    out["backtest"] = {"overall": bk.summarize(outcomes), "by_machine": bk.summarize_by_machine(outcomes)}
    return out


# ---- results --------------------------------------------------------------------------------------------------

def _err(step: str, e: BaseException) -> dict:
    tb = traceback.extract_tb(e.__traceback__)
    where = next((f"{Path(f.filename).name}:{f.lineno}" for f in reversed(tb) if "public_proof" not in f.filename),
                 None)
    return {"step": step, "error": f"{type(e).__name__}: {str(e)[:500]}", "where": where}


def _dataset_info(ds: ft.Dataset, folder: Path, verify: bool) -> dict:
    files = {}
    for name in ds.files:
        p = folder / name
        h = ft.sha256(p)
        files[name] = {"sha256": h, "pinned": h == ds.files[name], "bytes": p.stat().st_size}
    if verify and not all(f["pinned"] for f in files.values()):
        raise ft.ChecksumMismatch(f"{ds.key}: a file differs from the pinned SHA-256; run fetch again")
    return {"title": ds.title, "authors": list(ds.authors), "doi": ds.doi, "url": ds.url, "zenodo_record": ds.record,
            "version": ds.version, "published": ds.published, "licence": ds.licence, "files": files}


def run(data: Path, engine, *, verify: bool = True) -> dict:
    from rules import back_up_time, impact, input_checks as ic, table_mapping

    datasets = {ds.key: _dataset_info(ds, ds.folder(data), verify) for ds in ft.DATASETS}
    tenant, user = make_tenant(engine)
    app = App(engine, tenant, user)
    errors: list[dict] = []
    hc = heavy_clay(app, ft.HEAVY_CLAY.folder(data), errors)
    pi = piade(app, ft.PIADE.folder(data), errors)
    return {
        "method_version": METHOD_VERSION,
        "rules": {"impact": impact.METHOD_VERSION, "back_up_time": back_up_time.METHOD_VERSION,
                  "input_checks": ic.METHOD_VERSION, "table_mapping": table_mapping.METHOD_VERSION},
        "datasets": datasets,
        "heavy_clay": hc,
        "piade": pi,
        "errors": errors,
        "method_notes": METHOD_NOTES,
    }


METHOD_NOTES = [
    "Everything runs through the app on a local Postgres: the table import API (brief 145) with the AI proposer off, "
    "the store, and the fixed rules rules.impact (140), rules.kpi.pareto + rules.today.top_losses (cockpit), "
    "rules.back_up_time via the API's estimate_for (152) and rules.input_checks via the API's check_import (153).",
    "Heavy clay: the fixed rules place date, start, end, duration and stop type; a person (this script) confirms "
    "three more columns the rules leave unplaced: Stop -> fault code, Stop location -> machine, Stop group -> reason.",
    "Heavy clay: planned and unplanned stops are kept as the dataset's Stop type says. Only unplanned stops count "
    "as downtime, in our number and in the OEE exports' unplanned stop time.",
    "Heavy clay impact windows are the campaigns' own dates (first to last stop day of each log), not the app's "
    "30-day pilot windows: rules.impact normalises both to minutes per 30 calendar days.",
    "Heavy clay stop times are local plant time, read as UTC; every stop falls inside one shift (07:15-15:30), so "
    "no stop changes day.",
    "PIADE: only 'downtime' intervals are stops. Each machine is its own line, so the fallback 'same fault on any "
    "machine of the line' never mixes machines whose alarm codes may mean different things.",
    "PIADE backtest: each stop is estimated at the moment it started, as stored by the app (to the second); the app "
    "uses only stops that started strictly before. The actual duration is the dataset's own elapsed time.",
    "PIADE backtest sample: a fixed, seeded random sample of up to 1,000 stops per machine is estimated (about "
    "5,000 of about 92,000 stops; first set at 2,000, cut to 1,000 because full runs at 2,000 were stopped for "
    "low memory on the machine that ran them); every estimate still uses all earlier stops of that machine as history.",
    "Naive baseline: the median of every earlier stop on the same machine, any fault, with its 75th percentile as "
    "the upper bound.",
    "Input checks report what would be flagged for a person to review. Nothing is excluded automatically.",
]


def write(results: dict, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8",
                   newline="\n")


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Replay the public datasets through Racklore (brief 160).")
    ap.add_argument("--data", type=Path, default=ft.DATA_DIR, help="folder with heavy_clay/ and piade/")
    ap.add_argument("--out", type=Path, default=RESULTS)
    ap.add_argument("--page", type=Path, default=PAGE, help="render the landing page here ('' to skip)")
    ap.add_argument("--no-verify", action="store_true", help="do not require the pinned SHA-256 (synthetic data)")
    a = ap.parse_args(argv)
    url = os.environ.get("PUBLIC_PROOF_DATABASE_URL") or os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        print("set PUBLIC_PROOF_DATABASE_URL to an empty local Postgres database", file=sys.stderr)
        return 2
    engine = connect(url)
    try:
        results = run(a.data, engine, verify=not a.no_verify)
    finally:
        engine.dispose()
    write(results, a.out)
    log(f"wrote {a.out}")
    if str(a.page):
        from scripts.public_proof import page

        page.write(results, a.page)
        log(f"wrote {a.page}")
    return 1 if results["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
