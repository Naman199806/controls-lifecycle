"""Seed a demo tenant with a believable bottling line, for local dev and investor demos.

    python scripts/seed_demo.py --database-url postgresql://controls:controls@localhost:5432/controls
    python scripts/seed_demo.py --reset          # drop the demo tenant, then seed again

Everything in ``demo/`` is synthetic. Devices go through the real parsers and storeroom
items through the real importer, then into the database through ``store`` repositories.
The tenant and its owner come from ``store.tenants``; the only raw SQL creates the demo
auth user and, with --reset, deletes the demo tenant. Running it twice changes nothing.
"""
from __future__ import annotations

import argparse
import os
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml
from sqlalchemy import text

from parser import import_storeroom_csv, parse_aml, parse_gxworks_csv, parse_l5x
from store import (EvidenceIn, extractions, lines, machines, make_engine, plants,
                   service_session, storeroom, tenant_session, tenants)
from store import devices as device_repo

REPO = Path(__file__).resolve().parents[1]
DEMO_DIR = REPO / "demo"

_NS = uuid.UUID("6f1c3d1e-37de-4a5e-9d00-000000000037")
DEMO_TENANT_ID = uuid.uuid5(_NS, "demo-tenant")
DEMO_USER_ID = uuid.uuid5(_NS, "demo-user")
DEMO_TENANT_NAME = "Demo Bottling Co."
PLANT_NAME = "Demo Plant - Line 3 Bottling"
STOREROOM_NAME = "Line 3 Maintenance Storeroom"

# line name -> [(machine name, criticality, downtime $/h, file, parser, source kind)]
LAYOUT = {
    "Line 3 - Filling": [
        ("Filler PLC Cell", 5, 12000, "controllers/filler_line3.L5X", parse_l5x, "l5x"),
        ("Capper (servo)", 4, 9000, "controllers/capper_line3.aml", parse_aml, "aml"),
    ],
    "Line 3 - End of Line": [
        ("Case Packer (robot)", 3, 4000, "controllers/case_packer_line3.csv",
         parse_gxworks_csv, "gxworks_csv"),
    ],
}

# Two lifecycle facts waiting for a human to approve or reject in the review queue.
PROPOSALS = [
    dict(source_kind="manual_pdf", target_table="lifecycle_record", confidence=0.86,
         payload={"vendor": "Rockwell Automation", "catalog_number": "1756-ENBT",
                  "status": "discontinued", "successor": "1756-EN2T",
                  "source_url": "https://www.rockwellautomation.com/en-us/support/product/product-compatibility-migration/lifecycle-status.html"},
         evidence=[EvidenceIn(kind="url", locator={"url": "https://www.rockwellautomation.com/en-us/support/product/product-compatibility-migration/lifecycle-status.html"},
                              excerpt="1756-ENBT ... Discontinued ... Replacement: 1756-EN2T")]),
    dict(source_kind="chat", target_table="lifecycle_record", confidence=0.72,
         payload={"vendor": "Rockwell Automation", "catalog_number": "1756-L61",
                  "status": "discontinued", "successor": "1756-L71"},
         evidence=[EvidenceIn(kind="text_span", locator={"message": 1, "start": 0, "end": 58},
                              excerpt="Our L61 on the filler is end of life, Rockwell says go L71.")]),
]


@dataclass
class DemoData:
    machines: dict[str, list[tuple]] = field(default_factory=dict)  # line -> [(name, crit, cost, devices, source)]
    items: list = field(default_factory=list)


def load_demo_data(demo_dir: Path = DEMO_DIR) -> DemoData:
    """Parse every demo file with the real parsers. Pure; no database."""
    data = DemoData()
    for line_name, specs in LAYOUT.items():
        data.machines[line_name] = [
            (name, crit, cost, parse(demo_dir / rel).devices, source)
            for name, crit, cost, rel, parse, source in specs
        ]
    result = import_storeroom_csv(demo_dir / "storeroom.csv")
    if result.rejected:
        raise SystemExit(f"demo/storeroom.csv has rejected rows: {result.rejected}")
    data.items = list(result.items)
    return data


def _resolve_owner(engine, owner_email: str | None) -> uuid.UUID:
    """The demo tenant's owner.

    With --owner-email (real Supabase): an existing Supabase Auth user, so you can sign in as them.
    Without it (local dev / tests): a placeholder auth row; Supabase Auth owns that table, so this
    raw insert is only for databases where nobody signs in.
    """
    if owner_email:
        # Read auth.users as the connecting (owner) role: on Supabase, service_role cannot.
        with engine.connect() as conn:
            row = conn.execute(text("select id from auth.users where lower(email) = lower(:e)"),
                               {"e": owner_email.strip()}).first()
        if row is None:
            raise SystemExit(
                f"No Supabase Auth user with email {owner_email!r}. Create one first: "
                "Supabase dashboard > Authentication > Users > Add user.")
        return row.id
    with service_session(engine) as s:
        s.conn.execute(text("insert into auth.users (id) values (:u) on conflict do nothing"),
                       {"u": DEMO_USER_ID})
        return DEMO_USER_ID


def _bootstrap_tenant(engine, user_id: uuid.UUID) -> None:
    """The tenant and its owner membership through store.tenants (idempotent: fixed tenant id)."""
    with service_session(engine) as s:
        tenants.create(s, DEMO_TENANT_NAME, user_id, tenant_id=DEMO_TENANT_ID)


def reset(engine) -> None:
    """Delete the demo tenant; every tenant-owned row cascades with it."""
    with service_session(engine) as s:
        s.conn.execute(text("delete from tenant where id = :t"), {"t": DEMO_TENANT_ID})


def _find_plant(s):
    cursor = None
    while True:
        page = plants.list(s, cursor=cursor)
        for p in page.items:
            if p.name == PLANT_NAME:
                return p
        if not page.next_cursor:
            return None
        cursor = page.next_cursor


def seed(engine, demo_dir: Path = DEMO_DIR, *, do_reset: bool = False,
         owner_email: str | None = None) -> dict:
    """Create the demo tenant's plant data. Returns a summary. Idempotent."""
    data = load_demo_data(demo_dir)  # parse first: a bad file must not leave half a seed
    if do_reset:
        reset(engine)
    user_id = _resolve_owner(engine, owner_email)
    _bootstrap_tenant(engine, user_id)
    summary = {"tenant_id": str(DEMO_TENANT_ID), "user_id": str(user_id),
               "created": False, "lines": 0, "machines": 0, "devices": 0,
               "storeroom_items": 0, "proposals": 0}
    # One transaction: the seed lands whole or not at all.
    with tenant_session(engine, DEMO_TENANT_ID, user_id) as s:
        plant = _find_plant(s)
        if plant is not None:
            summary["plant_id"] = str(plant.id)
            return summary
        plant = plants.create(s, PLANT_NAME)
        for line_name, specs in data.machines.items():
            line = lines.create(s, plant.id, line_name)
            summary["lines"] += 1
            for name, crit, cost, devs, source in specs:
                m = machines.create(s, line.id, name, criticality=crit,
                                    downtime_cost_per_hour=cost)
                summary["machines"] += 1
                summary["devices"] += len(device_repo.upsert_from_ingest(
                    s, m.id, None, devs, source=source))
        room = storeroom.create(s, STOREROOM_NAME, plant_id=plant.id)
        summary["storeroom_items"] = storeroom.replace_items(s, room.id, data.items)
        for p in PROPOSALS:
            extractions.propose(s, source_kind=p["source_kind"], target_table=p["target_table"],
                                payload=p["payload"], confidence=p["confidence"],
                                evidence=p["evidence"])
            summary["proposals"] += 1
        summary["plant_id"] = str(plant.id)
        summary["created"] = True
    return summary


# ---- Demo use cases grounded in public data (brief 133) ----
# Five stories a plant manager or investor can click through. Public figures come from
# data/benchmarks/sources.yml with their source and year; every Racklore-specific number (minutes
# saved, OEE gain, payback) is computed here by a fixed formula and labelled DEMO_LABEL.

BENCHMARKS_FILE = REPO / "data" / "benchmarks" / "sources.yml"
DEMO_LABEL = "demo scenario on sample data"
DEMO_INDUSTRY = "fmcg"  # the demo plant is a bottling line (FMCG/CPG)
_INDUSTRIES = {"all", "automotive", "fmcg"}
_FIELDS = ("id", "figure", "industry", "publisher", "title", "year", "url", "accessed")


class BenchmarkError(ValueError):
    """The benchmark file or a use case's citations are invalid."""


@dataclass(frozen=True)
class Benchmark:
    id: str
    figure: str
    industry: str
    publisher: str
    title: str
    year: int
    url: str
    accessed: date


def load_benchmarks(path: Path = BENCHMARKS_FILE) -> dict[str, Benchmark]:
    """Read and validate the public benchmark sources. Pure; raises BenchmarkError."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise BenchmarkError(f"{path.name}: top level must be a mapping with 'sources'")
    rows = doc.get("sources")
    if not isinstance(rows, list) or not rows:
        raise BenchmarkError(f"{path.name}: 'sources' is empty")
    out: dict[str, Benchmark] = {}
    for i, row in enumerate(rows):
        where = f"{path.name} sources[{i}]"
        if not isinstance(row, dict):
            raise BenchmarkError(f"{where}: each source must be a mapping")
        missing = [f for f in _FIELDS if row.get(f) in (None, "")]
        if missing:
            raise BenchmarkError(f"{where}: missing {', '.join(missing)}")
        if not str(row["url"]).startswith("https://"):
            raise BenchmarkError(f"{where}: url must be https")
        if row["industry"] not in _INDUSTRIES:
            raise BenchmarkError(f"{where}: industry must be one of {sorted(_INDUSTRIES)}")
        if not isinstance(row["accessed"], date):
            raise BenchmarkError(f"{where}: accessed must be a date (YYYY-MM-DD)")
        if not isinstance(row["year"], int) or not 1990 <= row["year"] <= row["accessed"].year:
            raise BenchmarkError(f"{where}: year must be a year no later than the accessed date")
        if row["id"] in out:
            raise BenchmarkError(f"{where}: duplicate id {row['id']!r}")
        out[row["id"]] = Benchmark(**{f: row[f] for f in _FIELDS})
    return out


@dataclass(frozen=True)
class UseCase:
    id: str
    title: str
    machine: str
    sources: tuple[str, ...]
    industry: str = DEMO_INDUSTRY


USE_CASES: tuple[UseCase, ...] = (
    UseCase("night-shift-filler-stop", "Night-shift filler stop, owner away", "Filler PLC Cell",
            ("siemens-tcod-2024-fmcg", "abb-value-of-reliability")),
    UseCase("discontinued-ethernet-bridge", "Discontinued Ethernet bridge", "Filler PLC Cell",
            ("rockwell-1756-enbt", "abb-value-of-reliability")),
    UseCase("unapproved-plc-change", "The PLC change nobody approved", "Filler PLC Cell",
            ("copia-code-downtime", "servicemax-user-error")),
    UseCase("retrofit-proves-itself", "Retrofit that proves itself", "Filler PLC Cell",
            ("siemens-tcod-2024",)),
    UseCase("new-tech-expert-retired", "New tech, senior expert retired", "Filler PLC Cell",
            ("deloitte-mi-workforce-2024", "servicemax-user-error")),
)

# Scenario inputs (demo scenario on sample data).
FIX_MINUTES_WITH_SAVED_FIX = 18        # tech follows line main's saved E-101 fix from the floor app
FIX_MINUTES_WAITING_FOR_OWNER = 135    # call the owner at 2 a.m., wait, then fix
NO_SPARE_EXPOSURE_HOURS = 8            # bridge fails with no spare: emergency part plus install
RETROFIT_COST = 18_000                 # filler fixture retrofit, parts and labour
PLANNED_HOURS_PER_DAY = 20
OEE_BEFORE = (69.4, 70.8, 69.9, 70.3, 70.6, 69.7, 70.1, 70.4, 69.8, 70.0)  # 10 production days
OEE_AFTER = (73.0, 73.6, 72.9, 73.5, 73.2, 73.1, 73.4, 72.8, 73.3, 73.2)   # 10 production days


def check_use_cases(benchmarks: dict[str, Benchmark], use_cases=USE_CASES) -> None:
    """Every cited source exists and fits the use case's industry. Raises BenchmarkError."""
    for u in use_cases:
        for sid in u.sources:
            b = benchmarks.get(sid)
            if b is None:
                raise BenchmarkError(f"{u.id}: unknown source {sid!r}")
            if b.industry not in ("all", u.industry):
                raise BenchmarkError(f"{u.id}: {sid} is a {b.industry} figure; "
                                     f"this story is on a {u.industry} line (industry mismatch)")


def oee_gain(before, after) -> float:
    """Mean OEE after minus mean OEE before, in points, to one decimal."""
    if not before or not after:
        raise ValueError("OEE gain needs production days on both sides")
    return round(sum(after) / len(after) - sum(before) / len(before), 1)


def _n(key: str, label: str, value, unit: str, source: str = DEMO_LABEL) -> dict:
    return {"key": key, "label": label, "value": value, "unit": unit, "source": source}


def use_case_results(cost_per_hour: float) -> list[dict]:
    """The five stories' numbers from the filler's downtime cost setting. Fixed formulas, no AI."""
    saved = FIX_MINUTES_WAITING_FOR_OWNER - FIX_MINUTES_WITH_SAVED_FIX
    gain = oee_gain(OEE_BEFORE, OEE_AFTER)
    per_day = gain / 100 * PLANNED_HOURS_PER_DAY * cost_per_hour
    numbers = {
        "night-shift-filler-stop": [
            _n("minutes_with", "Fix time with line main's saved fix", FIX_MINUTES_WITH_SAVED_FIX, "min"),
            _n("minutes_without", "Fix time waiting for the owner", FIX_MINUTES_WAITING_FOR_OWNER, "min"),
            _n("minutes_saved", "Minutes saved", saved, "min"),
            _n("dollars_saved", "Downtime cost avoided", round(saved / 60 * cost_per_hour), "USD"),
        ],
        "discontinued-ethernet-bridge": [
            _n("discontinued_on", "1756-ENBT discontinued", "2021-12-31", "date", "rockwell-1756-enbt"),
            _n("replacement", "Functional replacement to check", "1756-EN2T", "catalog", "rockwell-1756-enbt"),
            _n("exposure_dollars", "Exposure if it fails with no spare",
               round(NO_SPARE_EXPOSURE_HOURS * cost_per_hour), "USD"),
        ],
        "unapproved-plc-change": [
            _n("unapproved_changes", "Rung changes with no approved change request", 1, "count"),
            _n("requests_filed_after", "Change requests filed after the fact", 1, "count"),
        ],
        "retrofit-proves-itself": [
            _n("oee_gain_points", "OEE gain", gain, "points"),
            _n("days_each_side", "Production days each side", len(OEE_BEFORE), "days"),
            _n("payback_days", "Payback", round(RETROFIT_COST / per_day, 1), "production days"),
        ],
        "new-tech-expert-retired": [
            _n("minutes_with", "Fix time from line main's cited answer", FIX_MINUTES_WITH_SAVED_FIX, "min"),
            _n("cited_sources", "Sources cited in the answer", 2, "count"),
        ],
    }
    return [{"id": u.id, "title": u.title, "machine": u.machine, "sources": list(u.sources),
             "numbers": numbers[u.id]} for u in USE_CASES]


def _sqlalchemy_url(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--database-url", default=os.environ.get("DATABASE_URL"),
                    help="Postgres URL (default: $DATABASE_URL)")
    ap.add_argument("--reset", action="store_true", help="delete the demo tenant first")
    ap.add_argument("--owner-email", help="existing Supabase Auth user who will own the demo tenant "
                    "(required on real Supabase so you can sign in as them)")
    args = ap.parse_args(argv)
    if not args.database_url:
        ap.error("--database-url or DATABASE_URL is required")
    engine = make_engine(_sqlalchemy_url(args.database_url))
    try:
        summary = seed(engine, do_reset=args.reset, owner_email=args.owner_email)
    finally:
        engine.dispose()
    if summary["created"]:
        print(f"Seeded '{PLANT_NAME}': {summary['lines']} lines, {summary['machines']} machines, "
              f"{summary['devices']} devices, {summary['storeroom_items']} storeroom items, "
              f"{summary['proposals']} pending proposals.")
    else:
        print(f"'{PLANT_NAME}' already seeded; nothing to do (use --reset to start over).")
    print(f"Demo tenant {summary['tenant_id']}  user {summary['user_id']}")
    check_use_cases(load_benchmarks())
    print(f"Demo use cases ({DEMO_LABEL}): open /use-cases for the five stories.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
