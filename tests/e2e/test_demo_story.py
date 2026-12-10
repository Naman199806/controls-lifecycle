"""E2E (brief 150): one demo story, the same numbers everywhere.

Always: the story files (data/rehearsal/stops.json + story.json) are consistent, the numbers worked out in
docs/demo-story.md follow from the stops by brief 140's rule, and the seed and the web demo carry the same figures.
With a database (STORE_TEST_DATABASE_URL): the seeded demo database gives back the same numbers from its stored
work orders. No network, no LLM.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "rehearsal"
DOC = ROOT / "docs" / "demo-story.md"
WEB_STORY = ROOT / "apps" / "web" / "lib" / "mock" / "story.test.ts"

_spec = importlib.util.spec_from_file_location("seed_demo_150", ROOT / "scripts" / "seed_demo.py")
seed_demo = importlib.util.module_from_spec(_spec)
sys.modules["seed_demo_150"] = seed_demo
_spec.loader.exec_module(seed_demo)

PLANT = json.loads((DATA / "stops.json").read_text(encoding="utf-8"))
STORY = json.loads((DATA / "story.json").read_text(encoding="utf-8"))


def _half(x: float, digits: int = 1) -> float:
    f = 10 ** digits
    return math.copysign(math.floor(abs(x) * f + 0.5) / f, x) + 0.0


def _day(s: str) -> date:
    return date.fromisoformat(s[:10])


def impact(stops: list[tuple[datetime, float, str, str]]) -> dict:
    """Brief 140's rule (impact-1) on (start, minutes, machine, code), written out independently of the web mirror."""
    def side(w: dict) -> dict:
        lo, hi = date.fromisoformat(w["start"]), date.fromisoformat(w["end"])
        mine = sorted(s for s in stops if lo <= s[0].date() <= hi)
        last: dict[tuple[str, str], datetime] = {}
        repeats = 0
        for t, _m, machine, code in mine:
            prev = last.get((machine, code))
            repeats += prev is not None and t - prev <= timedelta(days=14)
            last[(machine, code)] = t
        minutes = sum(m for _t, m, *_ in mine)
        return {"days": (hi - lo).days + 1, "stops": len(mine), "minutes": minutes,
                "mttr": _half(minutes / len(mine)), "repeats": repeats}
    b, p = side(STORY["baseline"]), side(STORY["pilot"])
    bm, pm = b["minutes"] / b["days"] * 30, p["minutes"] / p["days"] * 30
    recovered = _half(bm - pm)
    return {"baseline": b, "pilot": p, "recovered": recovered,
            "faster": _half(p["stops"] / p["days"] * 30 * (b["minutes"] / b["stops"] - p["minutes"] / p["stops"])),
            "fewer": _half((b["stops"] / b["days"] - p["stops"] / p["days"]) * 30 * b["minutes"] / b["stops"]),
            "dollars": _half(recovered * PLANT["cost_per_hour"] / 60, 0)}


EXPECTED = {"baseline": {"days": 30, "stops": 14, "minutes": 1135, "mttr": 81.1, "repeats": 6},
            "pilot": {"days": 30, "stops": 12, "minutes": 555, "mttr": 46.3, "repeats": 3},
            "recovered": 580.0, "faster": 417.9, "fewer": 162.1, "dollars": 208800.0}


def _story_stops() -> list[tuple[datetime, float, str, str]]:
    return [(datetime.fromisoformat(s["start"]), s["minutes"], s["machine"], s["code"]) for s in PLANT["stops"]]


# ---- always --------------------------------------------------------------------------------------------------

def test_one_plant_two_30_day_windows_every_stop_in_one():
    assert (PLANT["plant"], PLANT["line"]) == ("Lakeside Bottling", "Line 2")
    assert STORY["pilot"]["start"] == PLANT["day1"]
    b, p = STORY["baseline"], STORY["pilot"]
    assert (_day(b["end"]) + timedelta(days=1)) == _day(p["start"])
    assert (_day(b["end"]) - _day(b["start"])).days + 1 == 30 == (_day(p["end"]) - _day(p["start"])).days + 1
    assert all(_day(b["start"]) <= _day(s["start"]) <= _day(p["end"]) for s in PLANT["stops"])


def test_the_story_numbers_follow_from_the_stops_by_brief_140s_rule():
    assert impact(_story_stops()) == EXPECTED


def test_use_cases_are_dated_events_on_the_story_stops_with_the_cast():
    cast = {c["key"] for c in STORY["cast"]}
    assert len(cast) == len(STORY["cast"]) == 6
    by_wo = {s["wo"]: s for s in PLANT["stops"]}
    assert [e["id"] for e in STORY["use_cases"]] == [u.id for u in seed_demo.USE_CASES]
    for e in STORY["use_cases"]:
        assert STORY["pilot"]["start"] <= e["date"][:10] <= STORY["pilot"]["end"], e["id"]
        assert set(e["people"]) <= cast, e["id"]
        if "work_order" in e:
            s = by_wo[e["work_order"]]
            assert (s["machine"], s["code"], s["start"]) == (e["machine"], e["fault_code"], e["date"]), e["id"]
    retro = next(e for e in STORY["use_cases"] if e["id"] == "retrofit-proves-itself")
    for w in retro["before"]:
        assert by_wo[w]["code"] == "C22" and ("head 4" in by_wo[w]["note"] or "same head" in by_wo[w]["note"]), w
    assert all("head 2" in by_wo[w]["note"] for w in retro["not_this_head"])
    rejected = STORY["rejected_answer"]
    assert rejected["fault_code"] in PLANT["answers_wrong"]


def test_seed_web_and_doc_quote_the_same_numbers():
    doc = DOC.read_text(encoding="utf-8")
    for text in ("81.1 min", "46.3 min", "580 min a month", "417.9 min a month", "162.1 min a month",
                 "$208,800 a month", "$21,600 an hour", "Lakeside Bottling", "Sample data",
                 "1.35 h → 0.78 h", "$172,800", "$20,700", "$22,500", "$82,800", "102.5 min"):
        assert text in doc, text
    web = WEB_STORY.read_text(encoding="utf-8")
    for text in ('"81.1 min"', '"46.3 min"', '"580 min a month"', '"$208,800 a month"', '"$20,700"', '"$172,800"'):
        assert text in web, text
    results = {r["id"]: {n["key"]: n["value"] for n in r["numbers"]} for r in seed_demo.use_case_results()}
    assert results["night-shift-filler-stop"]["dollars_saved"] == 20700
    assert results["new-tech-expert-retired"]["dollars_saved"] == 22500
    assert results["discontinued-ethernet-bridge"]["exposure_dollars"] == 172800
    assert results["retrofit-proves-itself"]["downtime_cost_before"] == 82800
    assert seed_demo.PLANT_NAME == PLANT["plant"] and seed_demo.LINE_NAME == PLANT["line"]
    assert "sample data" in seed_demo.DEMO_TENANT_NAME.lower()


def test_no_real_company_names_in_the_story():
    text = (DATA / "stops.json").read_text(encoding="utf-8") + (DATA / "story.json").read_text(encoding="utf-8")
    for real in ("Krones", "Sidel", "Coca", "Pepsi", "Anheuser", "Nestl", "Heineken", "Diageo", "Unilever"):
        assert real not in text


# ---- with a database: the seeded demo database tells the same story -----------------------------------------

@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from sqlalchemy import text  # noqa: F401
    from store import make_engine
    sys.path.insert(0, str(Path(__file__).parent))
    from test_demo_seed import GRANTS, MIGRATIONS, SUPABASE_SHIM
    eng = make_engine(seed_demo._sqlalchemy_url(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if not raw.execute("select to_regclass('public.work_order')").fetchone()[0]:
            raw.execute(SUPABASE_SHIM)
            for f in sorted(MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute(GRANTS)
        # The seed's placeholder owner row: test_demo_seed's shim does not grant this (its DB tests fail on it).
        raw.execute("grant all on auth.users to service_role, authenticated")
    try:
        yield eng
    finally:
        eng.dispose()


def test_seeded_database_gives_back_the_same_numbers(engine):
    from sqlalchemy import text
    summary = seed_demo.seed(engine, do_reset=True)
    assert summary["work_orders"] == summary["work_orders_matched"] == 26
    with engine.begin() as c:
        rows = c.execute(text(
            "select w.opened_at, w.closed_at, m.name, w.failure_code from work_order w join machine m on m.id = w.machine_id "
            "where w.tenant_id = :t"), {"t": seed_demo.DEMO_TENANT_ID}).all()
        plant = c.execute(text("select p.name, l.name from plant p join line l on l.plant_id = p.id where p.tenant_id = :t"),
                          {"t": seed_demo.DEMO_TENANT_ID}).one()
    assert tuple(plant) == ("Lakeside Bottling", "Line 2")
    stops = [(o.replace(tzinfo=None), (cl - o).total_seconds() / 60, m, fc) for o, cl, m, fc in rows]
    assert impact(stops) == EXPECTED
