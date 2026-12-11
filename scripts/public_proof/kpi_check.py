"""KPI check on the public brick-plant data (brief 161): the plant's own OEE per shift next to Racklore's.

    PUBLIC_PROOF_DATABASE_URL=postgresql://... python scripts/public_proof/kpi_check.py [--data .public-data]

Reads the heavy-clay files as brief 160's fetch puts them (``.public-data/heavy_clay/``; Zenodo record 17855209,
DOI 10.5281/zenodo.17855209, CC BY 4.0; never committed), imports them through the real MES importer
(``POST /kpis/import``) into a throwaway tenant on a local, empty Postgres, then asks
``GET /lines/{id}/kpi-check`` for each campaign and writes ``docs/public-proof/kpi-check.json`` (deterministic: no
ids, no clock, no database URL).

Mapping (stated in the output and on the page):
  * Stop log: every stop is imported as it is; "Planned - Not included in OEE" stops are planned (they shorten
    planned production time); every other stop ("Unplanned", "Planned - Included in OEE") counts as a loss, as the
    plant's OEE counts it. The stop location is the machine. End times are cut to the minute in the file; the exact
    duration column wins (brief 161's importer rule).
  * Counts: one row per shift date. Shift start 07:15 (the plant's shift start); shift length = the plant's planned
    time + the "not included in OEE" stops of that day (so planned production time equals the plant's planned time).
    Good and total from the plant's counts. Ideal cycle = plant run time (good + slow production seconds) / plant
    ideal quantity, marked "derived": performance is therefore not an independent check; availability is.
  * The plant-reported availability, performance, quality and OEE columns are imported beside the counts.

No LLM, no network. Read-only toward plant systems: nothing here talks to a PLC, MES or CMMS.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
for _p in ("packages/parser/src", "packages/rules/src", "packages/store/src", "packages/jobqueue/src",
           "packages/ai/src", "services/api/src"):
    if str(ROOT / _p) not in sys.path:
        sys.path.insert(0, str(ROOT / _p))

OUT = ROOT / "docs" / "public-proof" / "kpi-check.json"
METHOD_VERSION = "kpi-check-1"
LINE = "Brick line"
SHIFT_START = "07:15"
NOT_IN_OEE = "planned - not included in oee"
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write"})
DATASET = {
    "title": "Overall Equipment Effectiveness and Downtime datasets in Heavy Clay production line",
    "authors": ["Panos Ntoas", "Andreas Kyprianou"], "record": "17855209", "doi": "10.5281/zenodo.17855209",
    "licence": "CC BY 4.0",
}
CAMPAIGNS = (
    # key, OEE export, stop log, expected share of shifts within 2 points (Claude's first pass, rules.kpi directly)
    ("before", "OEEdataset.csv", "DowntimeDataset.csv",
     {"shifts": 62, "oee": 0.97, "availability": 0.63, "quality": 1.0}),
    ("after", "OEEdataset_afterLSS.csv", "DowntimeDataset_afterLSS.csv",
     {"shifts": 43, "oee": 0.98, "availability": 0.98, "quality": 1.0}),
)


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


def read_csv(data: bytes) -> tuple[list[str], list[list[str]]]:
    """Headers and non-blank rows; empty spreadsheet columns are dropped."""
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    headers = next(reader)
    keep = [i for i, h in enumerate(headers) if h.strip()]
    rows = [[(r[i].strip() if i < len(r) else "") for i in keep] for r in reader if any(c.strip() for c in r)]
    return [headers[i].strip() for i in keep], rows


def _day(text: str) -> date:
    return datetime.strptime(text.strip(), "%m/%d/%y").date()


# ---- stop log -----------------------------------------------------------------------------------------------

_STOP_FIELDS = {"date": "date", "stop": "stop", "stopgroup": "group", "stoptype": "type", "stoplocation": "location",
                "stopstarttime": "start", "stopendtime": "end"}


def _stop_field(h: str) -> Optional[str]:
    k = _key(h)
    return "minutes" if k.startswith("stopduration") else _STOP_FIELDS.get(k)


@dataclass(frozen=True)
class StopLog:
    headers: list[str]
    rows: list[list[str]]
    col: dict[str, int]                  # field -> column index

    def get(self, row: list[str], fld: str) -> str:
        return row[self.col[fld]]

    def not_in_oee_seconds(self) -> dict[date, float]:
        out: dict[date, float] = defaultdict(float)
        for r in self.rows:
            if self.get(r, "type").strip().lower() == NOT_IN_OEE:
                out[_day(self.get(r, "date"))] += float(self.get(r, "minutes")) * 60
        return out


def read_stop_log(data: bytes) -> StopLog:
    headers, rows = read_csv(data)
    col = {f: i for i, h in enumerate(headers) if (f := _stop_field(h))}
    missing = {"date", "stop", "type", "location", "start", "end", "minutes"} - set(col)
    if missing:
        raise ValueError(f"stop log is missing columns: {sorted(missing)}")
    return StopLog(headers, rows, col)


def stops_csv(log: StopLog, line: str = LINE) -> tuple[bytes, dict[str, str]]:
    """The stop log as the plant exported it, plus a Line column and a Planned column (Y only for "not included
    in OEE"), and the column mapping a person would confirm in the import preview."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow([*log.headers, "Line", "Planned"])
    for r in log.rows:
        planned = "Y" if log.get(r, "type").strip().lower() == NOT_IN_OEE else "N"
        w.writerow([*r, line, planned])
    h = log.headers
    mapping = {"start": h[log.col["start"]], "end": h[log.col["end"]], "duration_minutes": h[log.col["minutes"]],
               "machine_ref": h[log.col["location"]], "line_ref": "Line", "reason_code": h[log.col["stop"]],
               "reason_text": h[log.col["group"]], "planned": "Planned"}
    return out.getvalue().encode("utf-8"), mapping


# ---- per-shift OEE export -----------------------------------------------------------------------------------

# Column order of both OEE exports (their header spellings differ: "Sumof goodProductionTimeSec" / "Sum of
# goodProdction"); checked by key prefix below.
_OEE_COLS = ("shiftdate", "oee", "availability", "performance", "quality", "good", "slow", "planned", "ideal",
             "plannedstops", "unplannedstops", "goodqty", "totalqty")


def _check_oee_headers(headers: Sequence[str]) -> None:
    keys = [_key(h) for h in headers]
    want = ("shiftdate", "oee", "availability", "performance", "quality", "sumofgood", "sumofslow", "sumofplanned",
            "sumofideal", "sumofplannedstops", "sumofunplannedstops", "sumofgoodqty", "sumoftotalqty")
    if len(keys) < len(want) or any(not k.startswith(w) for k, w in zip(keys, want)):
        raise ValueError(f"unexpected OEE export columns: {list(headers)}")


COUNTS_MAP = {"date": "Date", "line_ref": "Line", "start": "Shift start", "shift_minutes": "Shift minutes",
              "good": "Good", "total": "Total", "ideal_cycle_seconds": "Ideal cycle (s)",
              "plant_availability": "Availability", "plant_performance": "Performance", "plant_quality": "Quality",
              "plant_oee": "OEE", "ideal_cycle_basis": "Ideal cycle basis"}


def counts_csv(oee_export: bytes, log: StopLog, line: str = LINE) -> tuple[bytes, dict[str, str], list[dict]]:
    """One production row per shift date, with the plant-reported KPIs, and the column mapping. Also returns the
    days left out (no ideal quantity: no ideal cycle can be derived)."""
    headers, rows = read_csv(oee_export)
    _check_oee_headers(headers)
    extra = log.not_in_oee_seconds()
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(list(COUNTS_MAP.values())[:7] + ["Availability", "Performance", "Quality", "OEE", "Ideal cycle basis"])
    skipped = []
    for r in rows:
        v = dict(zip(_OEE_COLS, r))
        day = _day(v["shiftdate"])
        run_s = float(v["good"]) + float(v["slow"])
        ideal_qty = float(v["ideal"])
        if ideal_qty <= 0:
            skipped.append({"date": day.isoformat(), "reason": "no ideal quantity"})
            continue
        minutes = (float(v["planned"]) + extra.get(day, 0.0)) / 60
        w.writerow([day.isoformat(), line, SHIFT_START, f"{minutes:.4f}", v["goodqty"], v["totalqty"],
                    f"{run_s / ideal_qty:.6f}", v["availability"], v["performance"], v["quality"], v["oee"],
                    "derived"])
    return out.getvalue().encode("utf-8"), dict(COUNTS_MAP), skipped


# ---- app (local FastAPI on a throwaway tenant) --------------------------------------------------------------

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
                           {"n": f"KPI check {uid.hex[:8]}"}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


class App:
    """The import and KPI-check routes on a local FastAPI app (api.main is lead-owned), as the throwaway tenant's
    owner."""

    def __init__(self, engine, tenant: str, user: str) -> None:
        import api.db
        from api.core.auth import Principal
        from api.core.errors import ErrorMiddleware, install_error_handlers
        from api.routes import kpi_check, kpis
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        api.db.get_engine = lambda: engine   # the routes read the engine through this module attribute
        self.engine, self.tenant, self.user = engine, tenant, user
        who = Principal(kind="user", user_id=user, tenant_id=tenant, scopes=SCOPES)
        app = FastAPI()
        install_error_handlers(app)
        app.add_middleware(ErrorMiddleware)
        for r in (kpis.router, kpi_check.router):
            for route in r.routes:
                for dep in getattr(getattr(route, "dependant", None), "dependencies", []):
                    if dep.name == "principal":
                        app.dependency_overrides[dep.call] = lambda: who
            app.include_router(r)
        self.client = TestClient(app, raise_server_exceptions=False)

    def session(self):
        from store import tenant_session

        return tenant_session(self.engine, self.tenant, self.user)


def _ok(r, what: str) -> dict:
    if r.status_code >= 300:
        raise RuntimeError(f"{what}: HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


def make_line(app: App, locations: Sequence[str]) -> str:
    """Plant, line and one machine per stop location, as a person sets them up."""
    from store import lines, machines, plants

    with app.session() as s:
        p = plants.create(s, "Heavy clay plant (public data)")
        ln = lines.create(s, p.id, LINE)
        for loc in sorted(set(locations)):
            machines.create(s, ln.id, loc)
        return str(ln.id)


def import_file(app: App, name: str, data: bytes, kind: str, mapping: dict[str, str]) -> dict:
    r = app.client.post("/kpis/import", files={"file": (name, data, "text/csv")},
                        data={"kind": kind, "column_map": json.dumps(mapping)})
    got = _ok(r, f"import {name}")
    return {"file": name, "kind": got["kind"], "total_rows": got["total_rows"], "imported_rows": got["imported_rows"],
            "rejected_rows": got["rejected_rows"], "matched_rows": got["matched_rows"],
            "rejected": got["rejected"][:20]}


# ---- run ----------------------------------------------------------------------------------------------------

def _r(x: Optional[float], n: int = 4) -> Optional[float]:
    return None if x is None else round(x, n)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def summarise(check: dict, expected: dict) -> dict:
    tiles = {t["kpi"]: t for t in check["tiles"]}
    misses = []
    for s in check["shifts"]:
        for v in s["values"]:
            if v["within_tolerance"] is False:
                misses.append({"shift": s["label"], "kpi": v["kpi"], "plant": _r(v["plant"]),
                               "racklore": _r(v["racklore"]), "difference_points": _r(v["difference_points"], 2),
                               "stops_logged": s["stops_logged"], "coverage_warning": s["coverage_warning"] is not None})
    got = {k: {"compared": t["compared"], "within": t["within"], "share_within": _r(t["share_within"]),
               "max_abs_difference_points": _r(t["max_abs_difference_points"], 2),
               "coverage_warnings": t["coverage_warnings"]} for k, t in tiles.items()}
    return {
        "window": {"start": check["window"]["start"], "end": check["window"]["end"]},
        "shifts": len(check["shifts"]),
        "tiles": got,
        "expected_share_within": {k: v for k, v in expected.items() if k != "shifts"},
        "expected_shifts": expected["shifts"],
        "coverage_warnings": [s["label"] for s in check["shifts"] if s["coverage_warning"]],
        "ideal_cycle_basis": check["ideal_cycle_basis"],
        "independence": check["independence"],
        "notes": check["notes"],
        "misses": misses,
    }


def run(folder: Path, engine) -> dict:
    tenant, user = make_tenant(engine)
    app = App(engine, tenant, user)
    files = {}
    logs, counts = {}, {}
    for key, oee_name, stop_name, _ in CAMPAIGNS:
        sb, ob = (folder / stop_name).read_bytes(), (folder / oee_name).read_bytes()
        files[stop_name], files[oee_name] = _sha(sb), _sha(ob)
        logs[key] = read_stop_log(sb)
        counts[key] = ob
    locations = [logs[k].get(r, "location") for k in logs for r in logs[k].rows]
    line_id = make_line(app, locations)
    imports, skipped, out = [], {}, {}
    for key, oee_name, stop_name, expected in CAMPAIGNS:
        data, mapping = stops_csv(logs[key])
        imports.append(import_file(app, stop_name, data, "downtime", mapping))
        data, mapping, skipped[key] = counts_csv(counts[key], logs[key])
        imports.append(import_file(app, oee_name, data, "production", mapping))
    for key, oee_name, _, expected in CAMPAIGNS:
        days = sorted({_day(r[0]) for r in read_csv(counts[key])[1]})
        frm, to = f"{days[0].isoformat()}T00:00:00Z", f"{(days[-1] + timedelta(days=1)).isoformat()}T00:00:00Z"
        check = _ok(app.client.get(f"/lines/{line_id}/kpi-check", params={"from": frm, "to": to}), f"kpi-check {key}")
        out[key] = summarise(check, expected)
        out[key]["days_left_out"] = skipped[key]
    return {
        "method_version": METHOD_VERSION,
        "dataset": {**DATASET, "files_sha256": dict(sorted(files.items()))},
        "mapping": {
            "stops": ("'Planned - Not included in OEE' stops are planned; every other stop counts as a loss. Stop "
                      "location = machine. The exact duration column wins over end times cut to the minute."),
            "counts": ("One row per shift date; shift start 07:15; shift length = plant planned time + that day's "
                       "'not included in OEE' stops. Ideal cycle = plant run time / plant ideal quantity (derived)."),
            "tolerance_points": 2.0,
        },
        "imports": imports,
        "campaigns": out,
        "caveat": ("The plant's improvement between the campaigns came from its own Lean Six Sigma project. This "
                   "check only says whether Racklore's KPI matches the plant's own number for the same shift."),
    }


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=ROOT / ".public-data", help="folder holding heavy_clay/")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    url = os.environ.get("PUBLIC_PROOF_DATABASE_URL") or os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        print("set PUBLIC_PROOF_DATABASE_URL to an empty local Postgres database", file=sys.stderr)
        return 2
    folder = args.data / "heavy_clay"
    if not folder.is_dir():
        print(f"no {folder}: download Zenodo record 17855209 there first", file=sys.stderr)
        return 2
    results = run(folder, connect(url))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8")
    for key, c in results["campaigns"].items():
        t = c["tiles"]
        print(f"{key}: {c['shifts']} shifts; within 2 points: " + ", ".join(
            f"{k} {t[k]['within']}/{t[k]['compared']}" for k in ("availability", "performance", "quality", "oee")) +
            f"; coverage warnings {len(c['coverage_warnings'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
