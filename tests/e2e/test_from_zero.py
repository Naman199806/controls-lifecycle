"""E2E: Racklore from zero, with one invented plant's files of every kind.

An empty Postgres (every migration, RLS), the real app (``create_app``, dev auth, inline jobs, local documents), a new
tenant with nothing in it. ``scripts/sample_plant/make_files.py`` writes "Sample Juice Co., Line 3" (invented): PLC,
HMI, robot, MES, CMMS, storeroom, process data, PM, manual and floor-plan files. Each file goes through the public API the way a
plant engineer would upload it, and what Racklore read is checked against ``truth.json`` (what the generator wrote).

Brief 315, the line map on top of it: the DXF floor plan is imported and published, the reads the 2D and 3D maps make
agree with each other, and the machine card gives an operator, a technician and an engineer their own sections.
(That the maps draw in a browser is ``tests/browser/specs/stack/line-map.stack.ts``.)

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_from_zero.py -s
The run prints a table (kind, file, what was checked, result) and writes it to ``from-zero-report.md`` in tmp.
Brief 323: the tenant is new, so AI is off throughout. Every file kind is read by fixed rules or mapped by hand, and
nothing reaches the (recording) model client.

Read-only toward plant systems: only the Racklore API is called.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "sample_plant"))

import make_files  # noqa: E402

pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")


def _url() -> str:
    url = os.environ["STORE_TEST_DATABASE_URL"]
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    """An empty database with every migration: Racklore from zero."""
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        assert raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None, "needs a fresh, empty database"
        raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
        for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


sent: list = []


class _Model:
    """Stands where the provider client would be: a call here means data left while AI was off."""

    def complete(self, messages, **kw):
        sent.append(messages)
        raise AssertionError("the model was called while AI is off")


@pytest.fixture
def client(engine, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from jobqueue import set_dispatcher
    from jobqueue.documents import configure_documents
    from jobqueue.status import set_store
    from sqlalchemy import text
    from worker.app import app as celery_app

    tid, uid = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant (id, name) values (:t, :n)"), {"t": tid, "n": "Sample Juice Co."})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    env = {"APP_ENV": "dev", "DATABASE_URL": _url(),
           "DEV_TENANT_ID": str(tid), "DEV_USER_ID": str(uid), "JOBS_MODE": "inline", "JOBS_INLINE_WORKERS": "2",
           "DOCUMENT_STORE": "local", "DOCUMENT_ROOT": str(tmp_path / "documents")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    for k in ("REDIS_URL", "INGEST_API_KEY", "JOBS_INLINE_RUNNER", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL",
              "AI_PROVIDER", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "API_KEYS_JSON"):
        monkeypatch.delenv(k, raising=False)
    from api.core.settings import get_settings

    from worker.jobs import _store_engine

    get_settings.cache_clear()
    _store_engine.cache_clear()             # the worker keeps one engine per process: not another module's database
    monkeypatch.setattr("api.db._engine_for", lambda url: engine)
    sent.clear()
    monkeypatch.setattr("ai.core.config._build", lambda provider: _Model())
    old = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = False
    set_store(None)
    configure_documents(None)
    from api.main import create_app

    try:
        with TestClient(create_app()) as c:
            yield c
    finally:
        set_dispatcher(None)
        set_store(None)
        configure_documents(None)
        celery_app.conf.task_always_eager = old
        get_settings.cache_clear()
        _store_engine.cache_clear()         # this module's database is dropped after it: no later job may reuse it


class Run:
    def __init__(self, c, files: Path, truth: dict):
        self.c, self.files, self.truth, self.rows, self.ids = c, files, truth, [], {}

    def up(self, path: str, name: str, ok=(200, 201, 202), **data):
        r = self.c.post(path, files={"file": (name, (self.files / name).read_bytes())}, data=data or None)
        assert r.status_code in ok, f"POST {path} {name} -> {r.status_code}: {r.text[:400]}"
        return r.json() if r.content else None

    def wait(self, body):
        """A 202 job: poll until done (inline jobs finish quickly)."""
        if not isinstance(body, dict) or "job_id" not in body:
            return body
        import time
        for _ in range(60):                                   # 1/s: the web app polls slower than the rate limit
            j = self.c.get(f"/jobs/{body['job_id']}").json()
            if j.get("state") in ("succeeded", "failed", "interrupted"):
                assert j["state"] == "succeeded", f"job {j.get('state')}: {json.dumps(j.get('error'))[:300]}"
                return j.get("result") or j
            time.sleep(1)
        raise AssertionError(f"job {body['job_id']} did not finish")

    def step(self, kind: str, name: str, check: str, fn):
        try:
            got = fn()
            self.rows.append((kind, name, check, "pass", got or ""))
        except Exception as e:  # noqa: BLE001 - the table shows every failure, the test fails at the end
            self.rows.append((kind, name, check, "FAIL", str(e)[:300]))

    def table(self) -> str:
        out = ["| kind | file | checked | result | detail |", "|---|---|---|---|---|"]
        out += [f"| {k} | {n} | {c} | {r} | {str(d).replace('|', '/')} |" for k, n, c, r, d in self.rows]
        return "\n".join(out)


OPERATOR = {"identity", "live", "stop", "what_to_do"}
TECHNICIAN = OPERATOR | {"data_points", "alarms", "controls", "maintenance", "spares", "documents"}
ENGINEER = TECHNICIAN | {"process", "oee_trend", "losses"}


def card_per_role(c, engine, monkeypatch, line: str, m: dict, T: dict) -> str:
    """The owner, then two plain members of the line, ask for the same machine's card (brief 309)."""
    from api.core.settings import get_settings
    from sqlalchemy import text

    tenant, owner = os.environ["DEV_TENANT_ID"], os.environ["DEV_USER_ID"]

    def card() -> tuple[str, dict]:
        role, sections = None, {}
        for part in ("first", "later"):
            r = c.get(f"/machines/{m['Filler']}/summary", params={"for": "card", "part": part})
            assert r.status_code == 200, r.text
            role, sections = r.json()["role"], sections | r.json()["sections"]
        return role, sections

    def sign_in(user: str) -> None:
        monkeypatch.setenv("DEV_USER_ID", user)
        get_settings.cache_clear()

    people = {}
    for member in ("operator", "maintenance"):
        uid = str(uuid.uuid4())
        with engine.begin() as conn:
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                         {"t": tenant, "u": uid})
        r = c.post(f"/lines/{line}/members", json={"user_id": uid, "role": member, "display_name": f"Sample {member}"})
        assert r.status_code == 201, r.text
        people[member] = uid

    role, full = card()
    assert (role, set(full)) == ("engineer", ENGINEER), f"owner got {role} {sorted(full)}"
    assert (full["identity"]["name"], full["identity"]["line_name"]) == ("Filler", make_files.LINE)
    modules = {x["catalog_number"] for x in full["controls"]["modules"]}
    assert set(T["L3_Filler.L5X"]["catalog_numbers"]) <= modules, f"controls section holds {sorted(modules)}"
    try:
        for member, want, sections in (("operator", "operator", OPERATOR), ("maintenance", "technician", TECHNICIAN)):
            sign_in(people[member])
            role, got = card()
            assert (role, set(got)) == (want, sections), f"{member} got {role} {sorted(got)}"
    finally:
        sign_in(owner)
    return f"operator {len(OPERATOR)}, technician {len(TECHNICIAN)}, engineer {len(ENGINEER)} sections"


def test_every_file_kind_from_zero(client, engine, monkeypatch, tmp_path):
    files = tmp_path / "sample_plant"
    truth = make_files.make(files)
    T = truth["files"]
    run = Run(client, files, truth)
    c = client

    # ---- an empty workspace becomes a plant, a line and five machines --------------------------------------------
    assert c.get("/plants").json()["items"] == [], "a new tenant starts empty"
    assert c.get("/settings/ai").json()["ai_off"] is True, "a new company starts with AI off (brief 323)"
    plant = c.post("/plants", json={"name": truth["plant"]}).json()["id"]
    line = c.post(f"/plants/{plant}/lines", json={"name": truth["line"]}).json()["id"]
    m = {name: c.post(f"/lines/{line}/machines", json={"name": name}).json()["id"] for name in truth["machines"]}

    def eq(a, b, what):
        assert a == b, f"{what}: Racklore read {a}, the file has {b}"
        return f"{what} {a}"

    # 1-3. controller files -> installed base
    def plc(name, machine, want_key):
        body = run.wait(run.up(f"/machines/{m[machine]}/ingest", name))
        eq(body["devices_upserted"], len(T[name][want_key]), "devices")
        devs = c.get(f"/machines/{m[machine]}/devices").json()
        text = json.dumps(devs).replace(" ", "")
        missing = [x for x in T[name][want_key] if x.split("/")[0].replace(" ", "") not in text]
        assert not missing, f"not in the machine's device list: {missing}"
        return f"{len(T[name][want_key])} devices, every {want_key[:-1].replace('_', ' ')} on the machine"
    run.step("Rockwell L5X", "L3_Filler.L5X", "catalog numbers", lambda: plc("L3_Filler.L5X", "Filler", "catalog_numbers"))
    run.step("Siemens AML", "L3_Labeler.aml", "order numbers", lambda: plc("L3_Labeler.aml", "Labeler", "order_numbers"))
    run.step("Mitsubishi GX", "L3_Capper_modules.csv", "models", lambda: plc("L3_Capper_modules.csv", "Capper", "models"))

    # 4-5. robots
    def robot(name, machine):
        run.wait(run.up(f"/machines/{m[machine]}/ingest", name))
        sec = c.get(f"/machines/{m[machine]}/robot").json()
        assert sec.get("documents"), f"no robot document saved: {sec}"
        if T[name]["kind"] == "robot_alarm_csv":
            return eq(sec["alarm_count"], T[name]["rows"], "alarms") + f", by severity {sec['alarms_by_severity']}"
        want = T[name].get("program") or T[name].get("module")
        names = [p["name"] for p in sec["programs"]] + [p.get("module") or "" for p in sec["programs"]]
        assert any(want.lower() == (x or "").lower() for x in names), f"{want} not in programs {names}"
        return f"program {want} on the machine ({len(sec['programs'])} program(s))"
    run.step("FANUC TP program", "PALLET_L3.LS", "program saved", lambda: robot("PALLET_L3.LS", "Palletizer robot"))
    run.step("FANUC alarm history", "PALLET_L3_alarm_history.csv", "alarms saved",
             lambda: robot("PALLET_L3_alarm_history.csv", "Palletizer robot"))
    run.step("ABB RAPID module", "CasePack_L3.mod", "module saved", lambda: robot("CasePack_L3.mod", "Case packer robot"))

    # 6-7. MES
    def mes(name, kind, check):
        b = run.up("/kpis/import", name, kind=kind)
        return check(b)
    run.step("MES production", "MES_L3_production_Nov2026.csv", "rows imported, none rejected",
             lambda: mes("MES_L3_production_Nov2026.csv", "production",
                         lambda b: eq(b.get("imported_rows", b.get("imported")), T["MES_L3_production_Nov2026.csv"]["rows"], "rows")
                         + f", rejected {len(b.get('rejected') or [])}"))
    run.step("MES downtime", "MES_L3_downtime_Nov2026.csv", "rows imported, none rejected",
             lambda: mes("MES_L3_downtime_Nov2026.csv", "downtime",
                         lambda b: eq(b.get("imported_rows", b.get("imported")), T["MES_L3_downtime_Nov2026.csv"]["rows"], "rows")
                         + f", rejected {len(b.get('rejected') or [])}"))

    # 8-10. CMMS and storeroom
    def cmms(path, name, **data):
        b = run.wait(run.up(path, name, **data))
        n = b.get("imported") or b.get("imported_rows") or b.get("total_rows") or b.get("rows") or len(b.get("items") or [])
        return eq(n, T[name]["rows"], "rows") + f", rejected {len(b.get('rejected') or [])}"
    run.step("CMMS assets", "maximo_assets_LINE3.csv", "assets imported",
             lambda: cmms("/assets/import", "maximo_assets_LINE3.csv", plant_id=plant, normalize="false"))
    run.step("CMMS work orders", "maximo_workorders_LINE3.csv", "work orders imported",
             lambda: cmms("/work-orders/import", "maximo_workorders_LINE3.csv"))
    run.step("Storeroom", "storeroom_LINE3.csv", "parts imported", lambda: cmms("/storeroom/import", "storeroom_LINE3.csv"))

    # 11. process data
    def process():
        b = run.up(f"/machines/{m['Filler']}/process/import", "filler_process_L3.csv")
        return (eq(b["imported_samples"], T["filler_process_L3.csv"]["samples"], "samples")
                + f", rejected rows {b.get('rejected_rows')}")
    run.step("Process data (wide CSV)", "filler_process_L3.csv", "every sample imported", process)

    # 12. HMI
    def hmi_map():
        b = run.up(f"/machines/{m['Labeler']}/hmi/alarm-maps", "labeler_wincc_alarms.csv")
        n = b["created"] + b["updated"] + b["unchanged"]
        return eq(n, T["labeler_wincc_alarms.csv"]["rows"], "alarm texts")
    run.step("HMI alarm map (WinCC)", "labeler_wincc_alarms.csv", "alarm texts", hmi_map)

    def hmi_log():
        b = run.up(f"/machines/{m['Labeler']}/hmi/alarm-history", "labeler_alarm_log.csv", tz="UTC")
        n = b.get("alarms") or b.get("imported") or b.get("events")
        return eq(n, T["labeler_alarm_log.csv"]["alarms"], "alarms") + f" ({json.dumps(b)[:120]})"
    run.step("HMI alarm log (FactoryTalk)", "labeler_alarm_log.csv", "alarms", hmi_log)

    # 13. PM tasks
    def pm():
        b = run.up(f"/lines/{line}/pm/tasks/import", "pm_tasks_LINE3.csv")
        kinds = sorted(t["kind"] for t in b["tasks"])
        assert kinds == ["cleaning", "inspection", "replacement", "replacement"], f"task kinds {kinds}"
        return eq(b["created"], T["pm_tasks_LINE3.csv"]["rows"], "tasks") + f", kinds {kinds}, rejected {len(b['rejected'])}"
    run.step("PM task list", "pm_tasks_LINE3.csv", "tasks", pm)

    # 14. manual
    def manual():
        b = run.wait(run.up(f"/machines/{m['Filler']}/fault-codes/manuals", "filler_manual.pdf"))
        props = c.get(f"/machines/{m['Filler']}/fault-codes/proposals").json()
        items = props.get("items", props) if isinstance(props, dict) else props
        codes = sorted({p.get("code") for p in items})
        assert set(T["filler_manual.pdf"]["fault_codes"]) <= set(codes), f"proposed codes {codes}"
        return f"fault codes proposed {codes}"
    run.step("Manual PDF", "filler_manual.pdf", "fault codes", manual)

    # 15. a sheet no rule can read is mapped by hand; a photo is kept although nothing reads it (brief 323)
    def by_hand():
        body = b"Zork,Qux,Blip,Florp\n2026-11-02,Filler,12,Sample jam\n2026-11-03,Capper,7,Sample sensor\n"
        file = {"file": ("sample_stops.csv", body, "text/csv")}
        seen = c.post(f"/lines/{line}/table-import/preview", files=file, data={"source_name": "Sample stops"})
        assert seen.status_code == 200, seen.text
        mapping = {"Zork": "start", "Qux": "machine", "Blip": "duration", "Florp": "reason"}
        done = c.post(f"/lines/{line}/table-import", files=file,
                      data={"source_name": "Sample stops", "target": "stops", "mapping": json.dumps(mapping)})
        assert done.status_code == 201, done.text
        return eq(done.json()["imported"], 2, "rows") + " mapped by a person"
    run.step("Unknown columns", "sample_stops.csv", "mapped by hand", by_hand)

    def nameplate():
        import io

        from PIL import Image

        out = io.BytesIO()
        Image.new("RGB", (8, 8), "grey").save(out, "JPEG")
        refused = c.post("/nameplate", files={"file": ("plate.jpg", out.getvalue(), "image/jpeg")})
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "AI_OFF", refused.text
        kept = c.post("/floor/photos", files={"file": ("plate.jpg", out.getvalue(), "image/jpeg")},
                      data={"photo_id": str(uuid.uuid4())})
        assert kept.status_code == 201, kept.text
        return "photo kept; the details are typed in (the capture page offers it)"
    run.step("Nameplate photo", "plate.jpg", "no dead end with AI off", nameplate)

    # ---- after the upload, the plant has numbers -----------------------------------------------------------------
    def numbers():
        k = c.get(f"/lines/{line}/kpis").json()
        return f"line KPIs answered ({str(k)[:120]})"
    run.step("Day-one numbers", "(all of the above)", "line KPIs", numbers)

    # ---- the line map (brief 315): import the floor plan, publish it, read what the maps and the card read --------
    def floor_plan():
        name = "L3_floor_plan.dxf"
        out = run.up(f"/lines/{line}/layout-import/preview", name)
        matched = {i["machine_name"]: i["machine_id"] for i in out["items"] if i["machine_id"]}
        assert matched == m and not out["machines_unmatched"], f"matched {sorted(matched)}"
        body = {"width_mm": out["width_mm"], "height_mm": out["height_mm"],
                "items": [{"kind": i["kind"], "machine_id": i["machine_id"], "label": i["name"],
                           "footprint_mm": i["footprint_mm"]} for i in out["items"] if i["suggested"]]}
        confirmed = c.post(f"/lines/{line}/layout-import/confirm", json=body)
        assert confirmed.status_code == 200, confirmed.text
        saved = c.put(f"/lines/{line}/layout/draft", json=confirmed.json()["drawing"])
        assert saved.status_code == 200 and saved.json()["issues"] == [], saved.text
        done = c.post(f"/lines/{line}/layout/versions/{saved.json()['layout']['version']}/publish")
        assert done.status_code == 200, done.text
        return eq(len(matched), len(T[name]["machines"]), "machines") + " matched and published"
    run.step("Floor plan (DXF)", "L3_floor_plan.dxf", "import and publish", floor_plan)

    def drawn():
        layout = c.get(f"/lines/{line}/layout").json()["layout"]
        return layout, [i for i in layout["items"] if i["kind"] == "machine"]

    def map_2d():
        layout, machines = drawn()
        live = c.get(f"/lines/{line}/live", params={"params": 8})
        assert live.status_code == 200, live.text
        live_ids = {x["id"] for x in live.json()["machines"]}
        assert {i["machine_id"] for i in machines} == live_ids == set(m.values()), "drawing and live differ"
        conveyors = [i for i in layout["items"] if i["kind"] == "conveyor"]
        eq(len(conveyors), T["L3_floor_plan.dxf"]["conveyors"], "conveyors")
        for i in machines + conveyors:
            assert len(i["footprint"]) >= 3 and all(
                0 <= x <= layout["width_mm"] and 0 <= y <= layout["depth_mm"] for x, y in i["footprint"]
            ), f"{i['label']} is off the floor"
        return f"{len(machines)} machines on the floor, each with a live state"
    run.step("2D map", "(published layout)", "layout and live name the same machines", map_2d)

    def map_3d():
        _, machines = drawn()
        assert len(machines) == len(m) and all(i["height_mm"] > 0 for i in machines), "a machine has no height"
        return "every machine has a footprint and a height to raise"
    run.step("3D map", "(published layout)", "heights", map_3d)

    run.step("Machine card", "(all of the above)", "sections per role",
             lambda: card_per_role(c, engine, monkeypatch, line, m, T))

    report = run.table()
    (tmp_path / "from-zero-report.md").write_text(report, encoding="utf-8")
    print("\n" + report)
    fails = [r for r in run.rows if r[3] != "pass"]
    assert not fails, "\n" + report
    assert sent == [], "something was sent to a model while AI was off"
