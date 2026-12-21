"""E2E (brief 139): the pilot dress rehearsal. One synthetic plant through all 30 days, on the real stack.

Always (CI): the synthetic plant in ``data/rehearsal`` is consistent (every export agrees with ``stops.json``, no real
names), and the hand calculation in docs/runbooks/pilot-rehearsal.md gives the numbers written there.

With STORE_TEST_DATABASE_URL: ``scripts/rehearse_pilot.py`` walks the whole pilot through the real app
(``api.main.create_app``: every router, real auth in dev mode, Postgres with every migration and RLS, JOBS_MODE=inline
so the real worker jobs run in-process, local document storage). Only the clock is simulated: the routes' "today"
dependencies read the rehearsal's clock. IT review signed off -> day 1 import (no cleanup) -> day-one report -> 30 days
of stops with troubleshoot, verdicts and fixes -> day-25 results (MTTR and repeat stops equal the hand calculation)
-> case study draft -> approval link. No network, no LLM (no AI provider configured: answers come from the fault
table). Read-only toward plant systems.
"""
from __future__ import annotations

import csv
import io
import os
import sys
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "rehearsal"
sys.path.insert(0, str(ROOT / "scripts"))

import rehearse_pilot as rp  # noqa: E402

# The hand calculation, as written in docs/runbooks/pilot-rehearsal.md.
HAND = {"baseline": {"stops": 14, "minutes": 1135, "mttr_hours": 1.35, "repeat_faults": 4},
        "pilot": {"stops": 10, "minutes": 470, "mttr_hours": 0.78, "repeat_faults": 3}}


# ---- always: the synthetic plant ---------------------------------------------------------------------------

def test_hand_calculation_matches_the_runbook():
    plant = rp.load_plant()
    assert rp.expected(plant) == HAND
    runbook = (ROOT / "docs" / "runbooks" / "pilot-rehearsal.md").read_text(encoding="utf-8")
    for k in ("1135", "470", "1.35", "0.78"):
        assert k in runbook


def _rows(name: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO((DATA / "cmms" / name).read_text(encoding="utf-8"))))


def test_exports_agree_with_the_stop_list_and_keep_their_mess():
    plant = rp.load_plant()
    by_wo = {s.wo: s for s in plant.stops}
    seen: dict[str, int] = {}
    formats = set()
    for name in ("maximo_wo_export_2027-01-04.csv", "maximo_wo_export_2027-01-28.csv", "maximo_wo_export_2027-02-03.csv"):
        for r in _rows(name):
            formats.add("us" if "/" in r["REPORTDATE"] else "iso")
            if r["WORKTYPE"] == "PM":
                assert r["FAILURECODE"] == ""
                continue
            s = by_wo[r["WONUM"]]
            assert r["FAILURECODE"] == s.code and r["ASSETNUM"].endswith(s.machine.upper().replace(" ", ""))
            seen[r["WONUM"]] = seen.get(r["WONUM"], 0) + 1
    assert formats == {"us", "iso"}                                   # mixed date formats
    assert set(seen) == set(by_wo)                                    # every stop has its work order
    day1 = [r["WONUM"] for r in _rows("maximo_wo_export_2027-01-04.csv")]
    assert len(day1) - len(set(day1)) == 2                            # duplicate rows, as exported
    overlap = {r["WONUM"] for r in _rows("maximo_wo_export_2027-01-28.csv")} & set(day1)
    assert {"WO-24176", "WO-24182"} <= overlap                       # "last 30 days" re-export overlaps day 1
    log = list(csv.DictReader((DATA / "stop_log" / "line2_stops_2026-12-05_to_2027-02-02.csv").open(encoding="utf-8")))
    first, last = log[0]["Start Time"][:10], log[-1]["Start Time"][:10]
    assert (date.fromisoformat(last) - date.fromisoformat(first)).days + 1 == 60
    assert sum(r["Category"] == "Unplanned" for r in log) == len(plant.stops)


def test_no_real_names_and_text_manuals_render_as_pdf():
    text = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in DATA.rglob("*") if p.is_file())
    for real in ("Krones", "Sidel", "Coca", "Pepsi", "Anheuser", "Nestl"):
        assert real not in text
    assert "invented" in (DATA / "stops.json").read_text(encoding="utf-8")
    pypdf = pytest.importorskip("pypdf")
    pdf = rp.text_pdf((DATA / "manuals" / "RF-24_filler_manual.txt").read_text(encoding="utf-8"))
    pages = pypdf.PdfReader(io.BytesIO(pdf)).pages
    assert len(pages) == 3 and "F201" in pages[1].extract_text()


def test_shift_moves_every_date_in_an_export():
    raw = (DATA / "cmms" / "maximo_wo_export_2027-01-04.csv").read_text(encoding="utf-8")
    moved = rp.shift_text(raw, 10)
    assert "2026-12-16 07:10" in moved and "12/20/2026" in moved and "2026-12-06" not in moved
    assert rp.shift_text(raw, 0) == raw


# ---- with a database: the whole pilot on the real app --------------------------------------------------------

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
        if raw.execute("select to_regclass('public.case_study')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is not None:
                pytest.skip("database has an older schema; give the rehearsal a fresh database")
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


class SimClock:
    """The rehearsal moves it; the app's "today" / "now" dependencies read it."""
    simulated = True

    def __init__(self, now: datetime):
        self.now = now

    def set(self, when: datetime) -> None:
        self.now = when


CLOCK_DEPS = (("pilot", "get_pilot_today", "date"), ("day_one", "get_day_one_today", "date"),
              ("plans", "get_plans_today", "date"), ("it_review", "get_review_today", "date"),
              ("it_review", "get_review_now", "datetime"), ("answer_feedback", "get_answers_today", "date"))


@pytest.fixture
def stack(engine, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from jobqueue import set_dispatcher
    from jobqueue.documents import configure_documents
    from jobqueue.status import set_store
    from sqlalchemy import text
    from worker.app import app as celery_app

    tid, uid = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant (id, name) values (:t, :n)"), {"t": tid, "n": "Lakeside rehearsal"})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    env = {"APP_ENV": "dev", "DATABASE_URL": _url(), "DEV_TENANT_ID": str(tid), "DEV_USER_ID": str(uid),
           "JOBS_MODE": "inline", "JOBS_INLINE_WORKERS": "2", "DOCUMENT_STORE": "local",
           "DOCUMENT_ROOT": str(tmp_path / "documents")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    for k in ("REDIS_URL", "INGEST_API_KEY", "JOBS_INLINE_RUNNER", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL",
              "AI_PROVIDER", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "API_KEYS_JSON"):
        monkeypatch.delenv(k, raising=False)
    from api.core.settings import get_settings

    from worker.jobs import _store_engine

    get_settings.cache_clear()                 # settings cached by an earlier module may lack DATABASE_URL
    _store_engine.cache_clear()                # and the worker's engine may point at an earlier module's database
    monkeypatch.setattr("api.db._engine_for", lambda url: engine)   # one engine, whichever name a route imported
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = False
    set_store(None)
    configure_documents(None)
    from api.main import create_app
    from api.routes import answer_feedback, day_one, it_review, pilot, plans

    mods = {"pilot": pilot, "day_one": day_one, "plans": plans, "it_review": it_review,
            "answer_feedback": answer_feedback}
    clock = SimClock(datetime(2027, 1, 1, 9, tzinfo=timezone.utc))
    app = create_app()
    for mod, fn, kind in CLOCK_DEPS:
        app.dependency_overrides[getattr(mods[mod], fn)] = (
            (lambda: clock.now.date()) if kind == "date" else (lambda: clock.now))
    try:
        with TestClient(app) as client:
            yield client, clock
    finally:
        set_dispatcher(None)
        set_store(None)
        configure_documents(None)
        celery_app.conf.task_always_eager = old_eager
        get_settings.cache_clear()


def test_the_whole_pilot_on_the_real_stack(stack, tmp_path):
    client, clock = stack
    lines: list[str] = []
    r = rp.Rehearsal(http=client, clock=clock, out=lines.append)
    ok = r.run()
    table = r.table()
    assert ok, "\n" + table
    assert all(s.status == "pass" for s in r.steps), table          # nothing skipped with a simulated clock

    # the day-25 numbers are the hand calculation, both windows
    t = r.numbers["tracker"]
    assert (t["now"]["failures"], t["now"]["mttr_hours"], t["now"]["repeat_faults"]) == (10, 0.78, 3)
    b = r.numbers["baseline"]
    assert (b["failures"], b["mttr_hours"], b["repeat_faults"]) == (14, 1.35, 4)
    assert r.numbers["mttr_drop_pct"] == 42

    # the report file a person reads
    md = r.markdown("in-process")
    (tmp_path / rp.REPORT).write_text(md, encoding="utf-8")
    print(md)                                                          # in the CI log
    assert "**PASS**" in md and "| 1.35 |" in md and "| 0.78 |" in md

    # the PDFs a plant manager gets on day 25 say the same numbers
    pypdf = pytest.importorskip("pypdf")
    text = {k: " ".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(v)).pages)
            for k, v in r.numbers["pdfs"].items()}
    # The pilot report shows brief 140's rule (minutes): 1.35 h = 81.1 min before, 0.78 h = 47 min during.
    rep = text["pilot_report"]
    assert "81.1" in rep and "47" in rep and "571.0 downtime minutes recovered per month" in rep, rep[:600]
    assert "MTTR 1.35 h -> 0.78 h" in text["plan_results"], text["plan_results"][:600]
