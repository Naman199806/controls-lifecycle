"""E2E (brief 213): the plant's loss tree and fault map across routes, store, teams (200) and downtime events, on Postgres.

1. A plant starts from the sample tree, edits it (a rename keeps the id), imports a CSV, and maps fault codes from a CSV;
   the unmapped list shows the biggest fault minutes first, and a fault code suggests its reason (machine before model).
2. Dropping a reason is refused (retire it instead); retiring maps its history to another reason.
3. After go-live a direct edit is refused (409). A change request shows the re-rolled history before/after, needs
   Production and Quality, cannot be decided by its requester, and publishes only when both approve.
4. Another company sees none of it.

Real routes (``api.routes.loss_tree``) on a local app; no LLM, no network, synthetic data. Skips without a database.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
WRITE = frozenset({"plant:read", "plant:write"})


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.loss_tree')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:
                files = [MIGRATIONS / "0213_loss_tree.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture
def plant(engine):
    """Company A: an admin, a Production lead, a Quality lead and a requester; a line with a filler and a capper that have
    stops. Company B: one owner."""
    from store import lines, machines, plants, routing, tenant_session

    out: dict = {}
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Loss E2E a {uuid.uuid4().hex[:6]}"}).scalar_one()
        btid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Loss E2E b {uuid.uuid4().hex[:6]}"}).scalar_one()
        for key, name, role, tenant in (("admin", "Erin Admin", "owner", tid), ("prod", "Pat Production", "member", tid),
                                        ("qual", "Quinn Quality", "member", tid), ("req", "Rae Requester", "member", tid),
                                        ("b", "Bea Other", "owner", btid)):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tenant, "u": uid, "r": role})
            out[key] = (str(tenant), str(uid), name)
    a = out["admin"]
    with tenant_session(engine, a[0], a[1]) as s:
        p = plants.create(s, "Bottling plant")
        ln = lines.create(s, p.id, "Line 2")
        filler = machines.create(s, ln.id, "Filler 2")
        capper = machines.create(s, ln.id, "Capper 2")
        teams = {t["name"]: t["id"] for t in routing.config(s, p.id)["teams"]}
        for key, team in (("prod", "Production"), ("qual", "Quality")):
            routing.save_team(s, p.id, name=team, team_id=teams[team], lead=(uuid.UUID(out[key][1]), out[key][2]), members=[])
    base = datetime.now(timezone.utc) - timedelta(days=3)
    with engine.begin() as conn:
        for i, (machine, code, minutes) in enumerate(((filler.id, "F21", 30), (filler.id, "F21", 20), (filler.id, "F30", 90),
                                                      (capper.id, "F07", 10), (capper.id, "F31", 5))):
            start = base + timedelta(hours=i)
            conn.execute(text("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, planned, source) "
                              "values (:t, :l, :m, :k, :s, :e, :c, false, 'file')"),
                         {"t": a[0], "l": ln.id, "m": machine, "k": f"k{uuid.uuid4().hex}", "s": start, "e": start + timedelta(minutes=minutes), "c": code})
    out.update(plant=str(p.id), line=str(ln.id), filler=str(filler.id), capper=str(capper.id), teams={k: str(v) for k, v in teams.items()})
    return out


@pytest.fixture
def client(engine, monkeypatch):
    from v3_harness import make_client

    from api.routes import loss_tree as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    return make_client(routes.router)


def _as(who, plant, key):
    from v3_harness import principal
    t, u, _ = plant[key]
    who.current = principal(tenant=t, user=u, scopes=WRITE)
    return plant[key][2]


def _leaf(tree, name):
    return next(n for n in tree["nodes"] if n["name"] == name)


def test_edit_import_map_unmapped_and_suggest(plant, client):
    c, who = client
    name = _as(who, plant, "req")
    p = plant["plant"]
    assert c.get(f"/plants/{p}/loss-tree/reasons").json() == []                                      # no tree yet: empty, not created
    assert c.get(f"/plants/{p}/loss-tree").json()["tree"]["exists"] is False
    t = c.post(f"/plants/{p}/loss-tree/start", json={"your_name": name}).json()
    assert t["sample"] is True and t["version"] == 1 and {r["big_loss"] for r in t["reasons"]} == set(
        ("breakdowns", "setup_changeover", "minor_stops", "speed_loss", "startup_rejects", "production_rejects", "planned_stop"))
    assert c.post(f"/plants/{p}/loss-tree/start", json={"your_name": name}).status_code == 422       # only once
    # rename keeps the id; dropping a reason is refused
    nodes = [{k: n[k] for k in ("id", "parent_id", "name", "big_loss", "retired_into")} for n in t["nodes"]]
    jam = next(n for n in nodes if n["name"] == "Jam at infeed")
    jam["name"] = "Infeed jam"
    saved = c.put(f"/plants/{p}/loss-tree", json={"nodes": nodes, "your_name": name})
    assert saved.status_code == 200 and saved.json()["sample"] is False and _leaf(saved.json(), "Infeed jam")["id"] == jam["id"]
    dropped = c.put(f"/plants/{p}/loss-tree", json={"nodes": [n for n in nodes if n["id"] != jam["id"]], "your_name": name})
    assert dropped.status_code == 422 and "retired, never deleted" in dropped.json()["error"]["message"]
    # CSV import merges
    got = c.post(f"/plants/{p}/loss-tree/import", json={"csv_text": "level 1,level 2,level 3,big loss\nMinor stop,Capper,Cap jam,minor_stops\n", "your_name": name})
    assert got.status_code == 200 and _leaf(got.json(), "Cap jam")["big_loss"] == "minor_stops" and _leaf(got.json(), "Infeed jam")
    bad = c.post(f"/plants/{p}/loss-tree/import", json={"csv_text": "level 1,big loss\nX,sparkles\n", "your_name": name})
    assert bad.status_code == 422
    # unmapped faults: biggest minutes first (F30 = 90, F21 = 50, ...)
    un = c.get(f"/plants/{p}/loss-tree/fault-map/unmapped").json()
    assert [(i["code_key"], i["minutes"]) for i in un["items"]][:3] == [("f30", 90.0), ("f21", 50.0), ("f7", 10.0)]
    assert un["items"][0]["machine_name"] == "Filler 2" and un["minutes"] == 155.0
    # map by CSV: a machine line and a bad row reported plainly
    csv_text = ("code,reason,machine\nF21,Minor stop > Infeed > Infeed jam,Filler 2\nF30,Breakdown > Filler > Valve or seal failure,Filler 2\n"
                "F99,Nonsense,Filler 2\nF07,Minor stop > Capper > Cap jam,Nowhere 9\n")
    dry = c.post(f"/plants/{p}/loss-tree/fault-map/import", json={"csv_text": csv_text, "your_name": name}).json()
    assert [x["code"] for x in dry["lines"]] == ["F21", "F30"] and [e["row"] for e in dry["errors"]] == [4, 5] and dry["saved"] == 0
    done = c.post(f"/plants/{p}/loss-tree/fault-map/import", json={"csv_text": csv_text, "apply": True, "your_name": name}).json()
    assert done["saved"] == 2 and len(c.get(f"/plants/{p}/loss-tree/fault-map").json()) == 2
    after = c.get(f"/plants/{p}/loss-tree/fault-map/unmapped").json()
    assert [i["code_key"] for i in after["items"]] == ["f7", "f31"]                                  # the big ones are mapped now
    # suggestion: the machine's own line (fixed rule), a different code or machine gets none
    s = c.get(f"/plants/{p}/loss-tree/fault-map/suggest", params={"fault_code": "f021", "machine_id": plant["filler"]}).json()
    assert s["label"] == "Minor stop › Infeed › Infeed jam" and s["scope"] == "machine" and s["big_loss"] == "minor_stops"
    assert c.get(f"/plants/{p}/loss-tree/fault-map/suggest", params={"fault_code": "F21", "machine_id": plant["capper"]}).json() is None
    assert c.get(f"/plants/{p}/loss-tree/fault-map/suggest", params={"fault_code": "F77", "machine_id": plant["filler"]}).json() is None
    # a map line cannot point at a reason that is not there
    ghost = c.put(f"/plants/{p}/loss-tree/fault-map", json={"lines": [{"code": "F50", "reason_id": "ghost", "model": "X1"}], "your_name": name})
    assert ghost.status_code == 422 and "not an active leaf" in ghost.json()["error"]["message"]
    # model line used when the machine has none
    node = _leaf(got.json(), "Cap jam")
    assert c.put(f"/plants/{p}/loss-tree/fault-map", json={"lines": [{"code": "F07", "reason_id": node["id"], "model": "Capper Z"}], "your_name": name}).status_code == 200


def _live_plant(c, who, plant):
    name = _as(who, plant, "req")
    p = plant["plant"]
    t = c.post(f"/plants/{p}/loss-tree/start", json={"your_name": name}).json()
    jam = _leaf(t, "Jam at infeed")
    valve = _leaf(t, "Valve or seal failure")
    c.put(f"/plants/{p}/loss-tree/fault-map", json={"lines": [{"code": "F21", "reason_id": jam["id"], "machine_id": plant["filler"]},
                                                              {"code": "F30", "reason_id": valve["id"], "machine_id": plant["filler"]}], "your_name": name})
    assert c.post(f"/plants/{p}/loss-tree/go-live", json={"your_name": name}).status_code == 403     # admins only
    admin = _as(who, plant, "admin")
    live = c.post(f"/plants/{p}/loss-tree/go-live", json={"your_name": admin})
    assert live.status_code == 200 and live.json()["live"] is True
    return t, jam, valve


def test_after_go_live_changes_need_production_and_quality_with_before_after_numbers(plant, client):
    c, who = client
    t, jam, valve = _live_plant(c, who, plant)
    p = plant["plant"]
    name = _as(who, plant, "req")
    nodes = [{k: n[k] for k in ("id", "parent_id", "name", "big_loss", "retired_into")} for n in t["nodes"]]
    # a direct edit is refused: no back door
    direct = c.put(f"/plants/{p}/loss-tree", json={"nodes": nodes, "your_name": name})
    assert direct.status_code == 409 and "change request" in direct.json()["error"]["message"]
    assert c.put(f"/plants/{p}/loss-tree/fault-map", json={"lines": [], "your_name": name}).status_code == 409
    # propose: retire "Jam at infeed" into "Format change" (minor stops -> setup and changeover)
    fmt = _leaf(t, "Format change")
    changed = [dict(n) for n in nodes]
    next(n for n in changed if n["id"] == jam["id"])["retired_into"] = fmt["id"]
    pv = c.post(f"/plants/{p}/loss-tree/changes/preview", json={"target": "tree", "proposed": {"nodes": changed}}).json()
    rows = {r["loss"]: r for r in pv["rows"]}
    assert rows["minor_stops"]["before"] == 50.0 and rows["minor_stops"]["after"] == 0.0               # F21 stops via the map: 30 + 20
    assert rows["setup_changeover"]["after"] == 50.0 and pv["stops_moved"] == 2 and pv["days"] == 90
    made = c.post(f"/plants/{p}/loss-tree/changes", json={"target": "tree", "proposed": {"nodes": changed}, "title": "Fold jams into changeover",
                                                           "reason": "Jams at infeed are caused by format changes", "submit": True, "your_name": name})
    assert made.status_code == 200, made.text
    ch = made.json()
    assert ch["status"] == "in_review" and sorted(t["name"] for t in ch["teams"]) == ["Production", "Quality"] and ch["preview"]["stops_moved"] == 2
    # the requester cannot decide their own change; a non-member cannot decide for a team
    assert c.post(f"/loss-tree/changes/{ch['id']}/decisions", json={"team_id": plant["teams"]["Production"], "decision": "approve", "your_name": name}).status_code == 403
    pat = _as(who, plant, "prod")
    assert c.post(f"/loss-tree/changes/{ch['id']}/decisions", json={"team_id": plant["teams"]["Quality"], "decision": "approve", "your_name": pat}).status_code == 403
    assert c.post(f"/loss-tree/changes/{ch['id']}/decisions", json={"team_id": plant["teams"]["Production"], "decision": "reject", "your_name": pat}).status_code == 422  # reason needed
    half = c.post(f"/loss-tree/changes/{ch['id']}/decisions", json={"team_id": plant["teams"]["Production"], "decision": "approve", "your_name": pat}).json()
    assert half["status"] == "in_review" and half["waiting_for"] == ["Quality"]
    cur = c.get(f"/plants/{p}/loss-tree").json()["tree"]
    assert any(r["id"] == jam["id"] for r in cur["reasons"]) and cur["version"] == 1                    # not published yet
    quinn = _as(who, plant, "qual")
    done = c.post(f"/loss-tree/changes/{ch['id']}/decisions", json={"team_id": plant["teams"]["Quality"], "decision": "approve", "your_name": quinn}).json()
    assert done["status"] == "published" and done["published_at"]
    new = c.get(f"/plants/{p}/loss-tree").json()["tree"]
    assert new["version"] == 2 and not any(r["id"] == jam["id"] for r in new["reasons"])               # retired: no new stops
    mapped = {m["code_key"]: m for m in c.get(f"/plants/{p}/loss-tree/fault-map").json()}
    assert mapped["f21"]["reason_id"] == fmt["id"] and mapped["f21"]["big_loss"] == "setup_changeover"  # the map followed the retirement


def test_a_rejected_or_withdrawn_change_publishes_nothing_and_a_fault_map_change_works(plant, client):
    c, who = client
    t, jam, valve = _live_plant(c, who, plant)
    p = plant["plant"]
    name = _as(who, plant, "req")
    ops = {"ops": [{"code": "F31", "reason_id": valve["id"], "machine_id": plant["capper"]}, {"code": "F30", "reason_id": None, "machine_id": plant["filler"]}]}
    ch = c.post(f"/plants/{p}/loss-tree/changes", json={"target": "fault_map", "proposed": ops, "title": "Map F31, unmap F30", "reason": "Wrong line for F30",
                                                         "submit": True, "your_name": name}).json()
    assert ch["preview"]["stops_moved"] == 2 and ch["status"] == "in_review"
    pat = _as(who, plant, "prod")
    rej = c.post(f"/loss-tree/changes/{ch['id']}/decisions", json={"team_id": plant["teams"]["Production"], "decision": "reject", "comment": "F30 is right", "your_name": pat}).json()
    assert rej["status"] == "rejected" and len(c.get(f"/plants/{p}/loss-tree/fault-map").json()) == 2
    # a request with no reason cannot be sent; a withdrawn one is closed
    _as(who, plant, "req")
    draft = c.post(f"/plants/{p}/loss-tree/changes", json={"target": "fault_map", "proposed": ops, "title": "again", "your_name": name}).json()
    assert draft["status"] == "draft"
    assert c.post(f"/loss-tree/changes/{draft['id']}/submit", json={"your_name": name}).status_code == 422
    assert c.post(f"/loss-tree/changes/{draft['id']}/withdraw", json={"your_name": name, "reason": "mistake"}).json()["status"] == "withdrawn"
    # an approved fault map change applies the lines
    ok = c.post(f"/plants/{p}/loss-tree/changes", json={"target": "fault_map", "proposed": {"ops": ops["ops"][:1]}, "title": "Map F31", "reason": "New fault seen",
                                                         "submit": True, "your_name": name}).json()
    for key, team in (("prod", "Production"), ("qual", "Quality")):
        who_name = _as(who, plant, key)
        out = c.post(f"/loss-tree/changes/{ok['id']}/decisions", json={"team_id": plant["teams"][team], "decision": "approve", "your_name": who_name}).json()
    assert out["status"] == "published" and {m["code_key"] for m in c.get(f"/plants/{p}/loss-tree/fault-map").json()} == {"f21", "f30", "f31"}


def test_another_company_sees_nothing_and_cannot_touch_it(plant, client):
    c, who = client
    _live_plant(c, who, plant)
    p = plant["plant"]
    _as(who, plant, "b")
    r = c.get(f"/plants/{p}/loss-tree")
    assert r.status_code == 404                                                                       # the plant is not visible
    assert c.get(f"/plants/{p}/loss-tree/fault-map/unmapped").status_code == 404
