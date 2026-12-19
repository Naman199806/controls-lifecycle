"""E2E (brief 273): one KPI, one number, on every surface, for a plant west of UTC across a month end and the year end.

Synthetic plant "Portland" (America/Los_Angeles) with two lines running two shifts, the second one 16:00-24:00 local,
which is 00:00-08:00 UTC the next day. The same OEE is computed from `rules` directly, served by every API that shows it,
and compared at the displayed precision (one decimal of a percent). A difference is allowed only when the page says why
(a rolling window, or another scope). Roll-ups must equal the formula over summed parts, never a mean of percentages.
Real Postgres, no network, no LLM, synthetic data. Skips without STORE_TEST_DATABASE_URL.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
UTC = timezone.utc
LA = ZoneInfo("America/Los_Angeles")
FIRST = date(2026, 10, 26)                    # a Monday; the first week crosses the October/November month end
LAST = date(2027, 1, 10)                      # a Sunday; the data runs through the year end
NOW = datetime(2027, 1, 5, 12, tzinfo=UTC)    # Tuesday 04:00 in Portland: the last finished week is Dec 28 - Jan 3
YEAR_END_WEEK = date(2026, 12, 28)
MONTH_END_WEEK = date(2026, 10, 26)
KPIS = ("availability", "performance", "quality", "oee")


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def _utc(day: date, hour: int, minute: int = 0) -> datetime:
    """Plant-local wall clock -> UTC instant (hour 24 is the next midnight)."""
    return (datetime.combine(day, datetime.min.time()) + timedelta(hours=hour, minutes=minute)).replace(tzinfo=LA).astimezone(UTC)


@pytest.fixture(scope="module")
def world(engine):
    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "boss", "plant", "filler", "packer", "m_filler", "m_packer")}
    t = ids["tenant"]
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        x("insert into tenant (id, name) values (:t, 'Numbers')", t=t)
        x("insert into auth.users (id) values (:u)", u=ids["boss"])
        x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=t, u=ids["boss"])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Portland')", p=ids["plant"], t=t)
        for ln, name, m in (("filler", "Filler", "m_filler"), ("packer", "Packer", "m_packer")):
            x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, :n)", l=ids[ln], t=t, p=ids["plant"], n=name)
            x("insert into line_shift_calendar (line_id, tenant_id, tz, shifts) values (:l, :t, 'America/Los_Angeles', "
              "'[{\"name\":\"A\",\"start\":\"06:00\",\"end\":\"14:00\"},{\"name\":\"B\",\"start\":\"16:00\",\"end\":\"24:00\"}]')",
              l=ids[ln], t=t)
            x("insert into machine (id, tenant_id, line_id, name, criticality, downtime_cost_per_hour) "
              "values (:m, :t, :l, 'M', 3, 600)", m=ids[m], t=t, l=ids[ln])
        n = 0
        day = FIRST
        while day <= LAST:
            n += 1
            for ln, m, scale in (("filler", "m_filler", 1.0), ("packer", "m_packer", 0.8)):
                for shift, a, b in (("A", 6, 14), ("B", 16, 24)):
                    if ln == "packer" and shift == "B":
                        continue                    # the small line runs one shift: its weight in a roll-up is half
                    good = int((420 + 9 * (n % 11) + (35 if shift == "B" else 0)) * scale)
                    x("insert into production_run (tenant_id, line_id, natural_key, shift, started_at, ended_at, good_count, "
                      "scrap_count, ideal_cycle_seconds) values (:t, :l, :k, :s, :a, :b, :g, :sc, :ic)",
                      t=t, l=ids[ln], k=f"{ln}-{day}-{shift}", s=shift, a=_utc(day, a), b=_utc(day, b), g=good,
                      sc=3 + n % 5, ic=15 if ln == "packer" else 30)
                    stop = _utc(day, a + 2 + (n % 3), 10 * (n % 4))
                    x("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                      "reason_code, planned) values (:t, :l, :m, :k, :a, :b, 'JAM', false)", t=t, l=ids[ln], m=ids[m],
                      k=f"{ln}-{day}-{shift}-s", a=stop, b=stop + timedelta(minutes=(12 + 3 * (n % 6)) * (4 if ln == "packer" else 1)))
            day += timedelta(days=1)
    return ids


# ---- helpers --------------------------------------------------------------------------------------------------

def shown(v: float | None) -> float | None:
    """What a page prints for a percentage: one decimal of a percent."""
    return None if v is None else round(v * 100 + 1e-9, 1)


@pytest.fixture(scope="module")
def app(engine, world):
    from api.routes import cockpit, kpi_library, kpis, plant_hub, rollup, weekly_review
    from store import kpi_values, tenant_session
    from v3_harness import make_client, principal
    import rules.kpi_library as lib

    mp = pytest.MonkeyPatch()
    mp.setattr("api.db.get_engine", lambda: engine)
    for mod in (weekly_review, rollup, kpi_library):
        mp.setattr(mod, "_now", lambda: NOW)
    client, who = make_client(weekly_review.router, rollup.router, kpi_library.router, cockpit.router, kpis.router,
                              plant_hub.router)
    client.app.dependency_overrides[cockpit.get_cockpit_now] = lambda: NOW
    who.current = principal(tenant=world["tenant"], user=world["boss"])
    with tenant_session(engine, world["tenant"], world["boss"]) as s:
        lib.refresh(s, store=kpi_values, now=datetime(2026, 11, 4, 12, tzinfo=UTC))    # keeps the month-end week stored
        lib.refresh(s, store=kpi_values, now=NOW)
    yield client
    mp.undo()


def _rows(engine, world, line):
    from store import kpis as kpi_store, tenant_session

    lo, hi = datetime(2026, 10, 1, tzinfo=UTC), datetime(2027, 2, 1, tzinfo=UTC)
    with tenant_session(engine, world["tenant"], world["boss"]) as s:
        return kpi_store.runs_for_line(s, uuid.UUID(world[line]), lo, hi), kpi_store.events_for_line(s, uuid.UUID(world[line]), lo, hi)


def reference(engine, world, lines, start, end):
    """OEE straight from `rules`: the given lines together over [start, end), runs counted by their start."""
    from rules import kpi, weekly_review as wr

    periods, stops = [], []
    for ln in lines:
        runs, events = _rows(engine, world, ln)
        periods += wr.periods_from(runs)
        stops += wr.stops_from(events)
    mine = [p for p in periods if start <= p.start < end]
    return kpi.oee(mine, stops) if mine else None


def local_week(monday: date):
    from rules import weekly_review as wr

    return wr.week_for_monday(monday, "America/Los_Angeles")


def local_day(day: date):
    return _utc(day, 0), _utc(day + timedelta(days=1), 0)


WEEKS = (MONTH_END_WEEK, YEAR_END_WEEK)
LIB_KEY = {"availability": "availability", "performance": "performance", "quality": "quality_rate", "oee": "oee"}


def library_week(engine, world, app, owner_id, monday):
    """The stored weekly values the API serves: its trend shows the newest 8 weeks, the store has every one."""
    from store import kpi_values, tenant_session

    got = {}
    with tenant_session(engine, world["tenant"], world["boss"]) as s:
        for k, key in LIB_KEY.items():
            week = next((v for v in kpi_values.kpi_series(s, key, _kind(world, owner_id), owner_id, 104)
                         if str(v.period_start) == monday.isoformat()), None)
            got[k] = None if week is None or week.value is None else round(week.value, 1)
            api = app.get(f"/kpi-library/{key}?owner_id={owner_id}").json()["trend"]
            served = next((v for v in api if v["period_start"] == monday.isoformat()), None)
            assert served is None or served["value"] == (None if week is None else week.value), "API serves what is stored"
    return got


def _kind(world, owner_id):
    return "line" if owner_id in (world["filler"], world["packer"]) else "department"


# ---- one line, one week, every page ----------------------------------------------------------------------------

@pytest.mark.parametrize("monday", WEEKS)
def test_line_week_is_the_same_everywhere(engine, world, app, monday):
    wk = local_week(monday)
    ref = reference(engine, world, ["filler"], wk.start, wk.end)
    want = {k: shown(getattr(ref, k)) for k in KPIS}

    review = app.get(f"/lines/{world['filler']}/weekly-review?week={monday}").json()["report"]
    assert {k["key"]: shown(k["value"]) for k in review["kpis"]} == want, "weekly review"
    assert library_week(engine, world, app, world["filler"], monday) == want, "KPI library"


# ---- a plant: roll-ups are the formula over summed parts --------------------------------------------------------

@pytest.mark.parametrize("monday", WEEKS)
def test_plant_week_is_the_formula_over_summed_parts_everywhere(engine, world, app, monday):
    wk = local_week(monday)
    both = reference(engine, world, ["filler", "packer"], wk.start, wk.end)
    want = {k: shown(getattr(both, k)) for k in KPIS}
    lines = {ln: reference(engine, world, [ln], wk.start, wk.end) for ln in ("filler", "packer")}
    # the premise: an average of the two lines' percentages is NOT the plant's number, so this test can tell
    mean_oee = shown((lines["filler"].oee + lines["packer"].oee) / 2)
    assert mean_oee != want["oee"], "fixture must make a mean of percentages differ from the summed parts"

    if monday == YEAR_END_WEEK:                     # the roll-up shows the last finished week
        plant = app.get(f"/plants/{world['plant']}/overview").json()
        assert {k: shown(plant["totals"][k]) for k in KPIS} == want, "plant roll-up totals"
        for row in plant["lines"]:
            ref = lines["filler" if row["line_name"] == "Filler" else "packer"]
            assert {k: shown(row[k]) for k in KPIS} == {k: shown(getattr(ref, k)) for k in KPIS}, row["line_name"]
        company = app.get("/company/overview").json()
        assert {k: shown(company["totals"][k]) for k in KPIS} == want, "company roll-up (one plant)"
        assert shown(plant["totals"]["trend"][-1]) == want["oee"], "the trend ends on the same number"

    got = _plant_library_week(engine, world, app, monday)
    assert got == want, "KPI library, production department of the plant"


def _plant_library_week(engine, world, app, monday):
    from store import kpi_values, tenant_session

    out = {}
    with tenant_session(engine, world["tenant"], world["boss"]) as s:
        for k, key in LIB_KEY.items():
            owner = next(v for v in kpi_values.latest(s, kpi_key=key)
                         if v.owner_kind == "department" and v.owner_name == "Portland")
            week = next(v for v in kpi_values.kpi_series(s, key, "department", owner.owner_id, 104)
                        if str(v.period_start) == monday.isoformat())
            out[k] = round(week.value, 1)
    return out


# ---- plant-local days -------------------------------------------------------------------------------------------

def test_the_cockpit_today_is_the_plants_day_not_the_utc_day(engine, world, app):
    from api.routes import cockpit

    evening = datetime(2027, 1, 5, 4, tzinfo=UTC)          # 20:00 on Jan 4 in Portland, already Jan 5 in UTC
    app.app.dependency_overrides[cockpit.get_cockpit_now] = lambda: evening
    try:
        body = app.get(f"/lines/{world['filler']}/cockpit").json()["health"]
    finally:
        app.app.dependency_overrides[cockpit.get_cockpit_now] = lambda: NOW
    start, _ = local_day(date(2027, 1, 4))
    ref = reference(engine, world, ["filler"], start, evening)
    assert shown(body["today"]["oee"]) == shown(ref.oee)
    # the cockpit's week is a rolling 7 days ending now, and says so; it is the same maths over that window
    wk = reference(engine, world, ["filler"], evening - timedelta(days=7), evening)
    assert shown(body["week"]["oee"]) == shown(wk.oee)


def test_a_library_day_is_the_plants_day(engine, world, app):
    from store import kpi_values, tenant_session

    day = date(2027, 1, 3)                                  # its evening shift is Jan 4 in UTC
    start, end = local_day(day)
    ref = reference(engine, world, ["filler"], start, end)
    with tenant_session(engine, world["tenant"], world["boss"]) as s:
        rows = kpi_values._module  # noqa: F841 - the store has no day reader: read the table through its own query
        from store._sql import rows as sql
        got = sql(s, "select value from kpi_value where kpi_key = 'oee' and grain = 'day' and owner_kind = 'line' "
                     "and owner_id = :o and period_start = :d", o=uuid.UUID(world["filler"]), d=day)
    assert round(got[0].value, 1) == shown(ref.oee)
