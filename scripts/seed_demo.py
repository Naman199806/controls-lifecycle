"""Seed a demo tenant with the one demo story's plant, for local dev and investor demos.

    python scripts/seed_demo.py --database-url postgresql://controls:controls@localhost:5432/controls
    python scripts/seed_demo.py --reset          # drop the demo tenant, then seed again

The plant is the one demo story (brief 150, ``docs/demo-story.md``): Lakeside Bottling, Line 2, an
invented plant from ``data/rehearsal`` (brief 139), with its 60 days of stops as work orders. The web
demo, the tour, the use cases and the case study example tell the same story with the same numbers.
Everything is synthetic. Devices go through the real parsers, storeroom items and work orders through
the real importers, then into the database through ``store`` repositories.
The tenant and its owner come from ``store.tenants``; the only raw SQL creates the demo
auth user and, with --reset, deletes the demo tenant. Running it twice changes nothing.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml
from sqlalchemy import text

from parser import import_storeroom_csv, import_work_orders_csv, parse_aml, parse_gxworks_csv, parse_l5x
from store import (EvidenceIn, ai_switch, extractions, lines, machines, make_engine, plants,
                   service_session, storeroom, tenant_session, tenants, work_orders)
from store import devices as device_repo

REPO = Path(__file__).resolve().parents[1]
DEMO_DIR = REPO / "demo"
STORY_DIR = REPO / "data" / "rehearsal"

_NS = uuid.UUID("6f1c3d1e-37de-4a5e-9d00-000000000037")
DEMO_TENANT_ID = uuid.uuid5(_NS, "demo-tenant")
DEMO_USER_ID = uuid.uuid5(_NS, "demo-user")


def _story_json(name: str, story_dir: Path = STORY_DIR) -> dict:
    return json.loads((story_dir / name).read_text(encoding="utf-8"))


PLANT_SPEC = _story_json("stops.json")   # brief 139: plant, machines, the 26 unplanned stops, cost of downtime
STORY = _story_json("story.json")        # brief 150: cast, windows, the five use cases as dated events

DEMO_TENANT_NAME = "Lakeside Bottling (sample data)"
PLANT_NAME = PLANT_SPEC["plant"]
LINE_NAME = PLANT_SPEC["line"]
STOREROOM_NAME = STORY["storeroom"]["name"]
COST_PER_HOUR = PLANT_SPEC["cost_per_hour"]   # the plant's own figure: every machine on the serial line stops it

# line name -> [(machine name, criticality, downtime $/h, file, parser, source kind)]; file None: no controller file.
# The filler's controller is the story's (data/rehearsal); the capper and case packer use the synthetic files in demo/.
LAYOUT = {
    LINE_NAME: [
        ("Filler", 5, COST_PER_HOUR, STORY_DIR / STORY["controller"]["file"], parse_l5x, "l5x"),
        ("Capper", 4, COST_PER_HOUR, DEMO_DIR / "controllers/capper_line3.aml", parse_aml, "aml"),
        ("Labeler", 3, COST_PER_HOUR, None, None, None),
        ("Case Packer", 3, COST_PER_HOUR, DEMO_DIR / "controllers/case_packer_line3.csv",
         parse_gxworks_csv, "gxworks_csv"),
        ("Palletizer", 2, COST_PER_HOUR, None, None, None),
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
    work_orders: object = None                                      # parser.WorkOrderResult


def work_order_csv(stops: list[dict]) -> str:
    """The story's stops as a Maximo-style export: asset = machine name, closed = start + minutes to running."""
    rows = ["WONUM,DESCRIPTION,ASSETNUM,LOCATION,WORKTYPE,STATUS,REPORTDATE,ACTFINISH,FAILURECODE"]
    for s in stops:
        start = datetime.fromisoformat(s["start"])
        end = start + timedelta(minutes=s["minutes"])
        note = s["note"].replace(",", ";").replace('"', "'")
        rows.append(f"{s['wo']},{note},{s['machine']},LAKESIDE-L2,CM,CLOSE,{start:%Y-%m-%d %H:%M},"
                    f"{end:%Y-%m-%d %H:%M},{s['code']}")
    return "\n".join(rows) + "\n"


def load_demo_data(demo_dir: Path = DEMO_DIR) -> DemoData:
    """Parse every demo file with the real parsers and importers. Pure; no database."""
    data = DemoData()
    for line_name, specs in LAYOUT.items():
        data.machines[line_name] = [
            (name, crit, cost, parse(path).devices if parse else [], source)
            for name, crit, cost, path, parse, source in specs
        ]
    room = STORY_DIR / STORY["storeroom"]["file"]
    result = import_storeroom_csv(room)
    if result.rejected:
        raise SystemExit(f"{room.name} has rejected rows: {result.rejected}")
    data.items = list(result.items)
    data.work_orders = import_work_orders_csv(work_order_csv(PLANT_SPEC["stops"]).encode("utf-8"), format="maximo")
    if data.work_orders.rejected or len(data.work_orders.orders) != len(PLANT_SPEC["stops"]):
        raise SystemExit(f"story work orders did not import cleanly: {data.work_orders.rejected}")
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
    # As the connecting (owner) role too: service_role has no grant on auth.users, here or on Supabase.
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u) on conflict do nothing"),
                     {"u": DEMO_USER_ID})
    return DEMO_USER_ID


def _bootstrap_tenant(engine, user_id: uuid.UUID) -> None:
    """The tenant and its owner membership through store.tenants (idempotent: fixed tenant id)."""
    with service_session(engine) as s:
        tenants.create(s, DEMO_TENANT_NAME, user_id, tenant_id=DEMO_TENANT_ID)
        ai_switch.start_on(s, DEMO_TENANT_ID)  # the demo company stays on; new companies start off (brief 323)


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
               "storeroom_items": 0, "proposals": 0, "work_orders": 0, "work_orders_matched": 0}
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
                if devs:
                    summary["devices"] += len(device_repo.upsert_from_ingest(
                        s, m.id, None, devs, source=source))
        room = storeroom.create(s, STOREROOM_NAME, plant_id=plant.id)
        summary["storeroom_items"] = storeroom.replace_items(s, room.id, data.items)
        imp = work_orders.save_import(s, "lakeside_line2_stops.csv", data.work_orders)
        summary["work_orders"], summary["work_orders_matched"] = imp.imported_rows, imp.matched_rows
        for p in PROPOSALS:
            extractions.propose(s, source_kind=p["source_kind"], target_table=p["target_table"],
                                payload=p["payload"], confidence=p["confidence"],
                                evidence=p["evidence"])
            summary["proposals"] += 1
        summary["plant_id"] = str(plant.id)
        summary["created"] = True
    return summary


# ---- Demo use cases grounded in public data (brief 133) ----
# Five stories a plant manager or investor can click through, as dated events in the one demo story
# (data/rehearsal/story.json). Public figures come from data/benchmarks/sources.yml with their source and
# year; every Racklore-specific number is computed here from the story's stops and labelled DEMO_LABEL.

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
    UseCase("night-shift-filler-stop", "Night-shift filler stop, owner away", "Filler",
            ("siemens-tcod-2024-fmcg", "abb-value-of-reliability")),
    UseCase("discontinued-ethernet-bridge", "Discontinued Ethernet bridge", "Filler",
            ("rockwell-1756-enbt", "abb-value-of-reliability")),
    UseCase("unapproved-plc-change", "The PLC change nobody approved", "Filler",
            ("copia-code-downtime", "servicemax-user-error")),
    UseCase("retrofit-proves-itself", "Retrofit that proves itself", "Capper",
            ("siemens-tcod-2024",)),
    UseCase("new-tech-expert-retired", "New tech, senior expert retired", "Filler",
            ("deloitte-mi-workforce-2024", "servicemax-user-error")),
)

# Scenario inputs (demo scenario on sample data), the same as apps/web/lib/mock/story.ts.
CLUTCH_COST = 310                      # CP-CLUTCH-H4 in the story's storeroom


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


def _round_half(x: float, digits: int = 1) -> float:
    """Half away from zero, like the web mirror (Python's round() is half-to-even)."""
    f = 10 ** digits
    return math.copysign(math.floor(abs(x) * f + 0.5) / f, x) + 0.0


def _stop(wo: str) -> dict:
    return next(s for s in PLANT_SPEC["stops"] if s["wo"] == wo)


def _event(use_case_id: str) -> dict:
    return next(e for e in STORY["use_cases"] if e["id"] == use_case_id)


def baseline_mean(machine: str, code: str) -> float:
    """Mean minutes of the same fault on the same machine in the 30 days before the pilot, to 0.1."""
    w = STORY["baseline"]
    xs = [s["minutes"] for s in PLANT_SPEC["stops"]
          if s["machine"] == machine and s["code"] == code and w["start"] <= s["start"][:10] <= w["end"]]
    if not xs:
        raise ValueError(f"no {machine} {code} stops before the pilot")
    return _round_half(sum(xs) / len(xs))


def _n(key: str, label: str, value, unit: str, source: str = DEMO_LABEL) -> dict:
    return {"key": key, "label": label, "value": value, "unit": unit, "source": source}


def use_case_results(cost_per_hour: float = COST_PER_HOUR) -> list[dict]:
    """The five stories' numbers from the story's stops and the plant's cost. Fixed formulas, no AI.
    Same formulas as apps/web/lib/mock/story.ts storyNumbers."""
    per_min = cost_per_hour / 60

    def fix_numbers(use_case_id: str, with_label: str) -> list[dict]:
        st = _stop(_event(use_case_id)["work_order"])
        before = baseline_mean(st["machine"], st["code"])
        saved = _round_half(before - st["minutes"])
        return [_n("minutes_with", with_label, st["minutes"], "min"),
                _n("minutes_before", f"{st['machine']} {st['code']} before the pilot (mean)", before, "min"),
                _n("minutes_saved", "Minutes saved", saved, "min"),
                _n("dollars_saved", "Downtime cost avoided", round(saved * per_min), "USD")]

    retro = _event("retrofit-proves-itself")
    head4 = [_stop(wo) for wo in retro["before"]]
    head4_minutes = sum(s["minutes"] for s in head4)
    numbers = {
        "night-shift-filler-stop": fix_numbers("night-shift-filler-stop", "Fix time with line main's saved fix"),
        "discontinued-ethernet-bridge": [
            _n("discontinued_on", "1756-ENBT discontinued", "2021-12-31", "date", "rockwell-1756-enbt"),
            _n("replacement", "Functional replacement to check", "1756-EN2T", "catalog", "rockwell-1756-enbt"),
            _n("on_shelf", "Spares on the shelf", 0, "count"),
            _n("exposure_dollars", "Exposure if it fails with no spare",
               round(_event("discontinued-ethernet-bridge")["exposure_hours"] * cost_per_hour), "USD"),
        ],
        "unapproved-plc-change": [
            _n("unapproved_changes", "Rung changes with no approved change request", 1, "count"),
            _n("requests_filed_after", "Change requests filed after the fact", 1, "count"),
        ],
        "retrofit-proves-itself": [
            _n("head4_before", "Head 4 torque faults in the 30 days before", len(head4), "stops"),
            _n("head4_before_minutes", "Their downtime", head4_minutes, "min"),
            _n("head4_after", "Head 4 torque faults in the pilot after the swap", len(retro["after"]), "stops"),
            _n("downtime_cost_before", "Their downtime cost", round(head4_minutes * per_min), "USD"),
            _n("part_cost", "Part: clutch assembly CP-CLUTCH-H4", CLUTCH_COST, "USD"),
        ],
        "new-tech-expert-retired": [
            *fix_numbers("new-tech-expert-retired", "Fix time from line main's cited answer"),
            _n("cited_sources", "Sources cited in the answer", len(_event("new-tech-expert-retired")["cited"]), "count"),
        ],
    }
    return [{"id": u.id, "title": u.title, "machine": u.machine, "sources": list(u.sources),
             "date": _event(u.id)["date"], "numbers": numbers[u.id]} for u in USE_CASES]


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
        print(f"Seeded '{PLANT_NAME}, {LINE_NAME}' (sample data): {summary['lines']} line, "
              f"{summary['machines']} machines, {summary['devices']} devices, "
              f"{summary['storeroom_items']} storeroom items, {summary['work_orders']} work orders "
              f"({summary['work_orders_matched']} matched), {summary['proposals']} pending proposals.")
    else:
        print(f"'{PLANT_NAME}' already seeded; nothing to do (use --reset to start over).")
    print(f"Demo tenant {summary['tenant_id']}  user {summary['user_id']}")
    check_use_cases(load_benchmarks())
    print(f"Demo use cases ({DEMO_LABEL}): open /use-cases for the five stories.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
