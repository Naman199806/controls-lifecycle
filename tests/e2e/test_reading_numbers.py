"""E2E (brief 394): a plant writes numbers and dates its own way, through the API on Postgres with RLS.

A European work-order export is previewed (the column says what "1,250" means; a column that cannot say is shown with
its reading), switched, imported; the choice is kept for that file format. The import is listed under files read
before and compared, read only, with the file. Another company sees none of it. Synthetic files only.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

HEAD = "WONUM,DESCRIPTION,ASSETNUM,WORKTYPE,REPORTDATE,DOWNTIME\n"
UNSURE = (HEAD + "S-1,Sample jam,Sample press,CM,05/06/2026,\"1,250\"\n").encode()
CLEAR = (HEAD + "S-2,Sample jam,Sample press,CM,13.05.2026,\"12,50\"\nS-3,Sample jam,Sample press,CM,14.05.2026,\"1.250\"\n").encode()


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


def _company(engine, name):
    from sqlalchemy import text

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


def test_numbers_the_way_the_plant_writes_them(engine, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import import_recheck, work_orders

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(work_orders.router, import_recheck.router)
    mine, other = _company(engine, "Sample plant"), _company(engine, "Other sample plant")
    who.current = principal(tenant=mine[0], user=mine[1])

    def post(path, data, **fields):
        r = c.post(path, files={"file": ("sample.csv", data, "text/csv")}, data=fields)
        assert r.status_code == 200, r.text
        return r.json()

    # nothing settles "1,250": the preview says how it was read
    first = post("/work-orders/preview", UNSURE)
    notes = {n["kind"]: n for n in first["readings"]}
    assert (notes["number"]["example"], notes["number"]["value"], notes["number"]["other"]) == ("1,250", "1250", "1.25")
    assert (notes["date"]["value"], notes["date"]["other"]) == ("2026-05-06", "2026-06-05")

    # a column that does say: no question, decimal comma and day first
    clear = post("/work-orders/preview", CLEAR)
    assert [n for n in clear["readings"] if n["kind"] == "number"] == []

    # the person switches and imports; the next preview of this file format remembers
    post("/work-orders/import", UNSURE, decimal=",", day_first="true")
    again = post("/work-orders/preview", UNSURE)
    assert {n["kind"]: n["value"] for n in again["readings"]} == {"number": "1.25", "date": "2026-06-05"}

    # files read before: listed, compared read only
    listed = c.get("/imports/recheck").json()["items"]
    assert [i["kind"] for i in listed] == ["work_orders"]
    path = f"/imports/recheck/work_orders/{listed[0]['id']}"
    got = post(path, UNSURE)
    assert got["compared"] > 0 and got["differing"] == 0          # read today with the kept choice, as stored

    # a file that reads differently shows each stored value beside the new one, and changes nothing
    changed = post(path, UNSURE.replace(b"1,250", b"2,500"))
    assert [d["field"] for d in changed["differences"]] == ["downtime_minutes"]
    assert post(path, UNSURE) == got

    # another company: no list, no comparison, and its own choice
    who.current = principal(tenant=other[0], user=other[1])
    assert c.get("/imports/recheck").json()["items"] == []
    assert c.post(path, files={"file": ("sample.csv", UNSURE, "text/csv")}).status_code == 404
    theirs = post("/work-orders/preview", UNSURE)
    assert {n["kind"]: n["value"] for n in theirs["readings"]} == {"number": "1250", "date": "2026-05-06"}
